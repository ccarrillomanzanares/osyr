---
id: login-and-session
title: Der Anmeldebildschirm, die Sitzung und der Sperrbildschirm
short: Anmeldung & Sitzung
summary: Wer sich wie anmeldet: osyr-getty auf tty1, der in einem Terminal gezeichnete greetd-Anmeldebildschirm, die PAM-Stacks, osyr-session startet sway, die eigenen Dienste der Person, sobald ihr Home offen ist, das Abmelden und der Sperrbildschirm.
commit: c938481d
---

## Warum es diesen Baustein gibt {#why}

Nachdem der Computer gestartet ist, muss jemand entscheiden, wer ihn benutzen darf, und dann den Desktop dieser Person starten. Bei OSYR muss das in drei verschiedenen Lagen funktionieren:

- auf dem **USB-Stick**, wo es eine Person gibt, `osyr`, und kein Passwort: Der Desktop soll einfach erscheinen;
- auf einer **installierten Festplatte**, wo jede Person ein Passwort und ein verschlüsseltes Home hat ([[people-and-homes]]): Ein Anmeldebildschirm muss die Personen auflisten, das Passwort prüfen und es an das Programm weitergeben, das das Home öffnet;
- wenn etwas **kaputtgeht** (keine Grafikkarte, der grafische Bildschirm stürzt ab): Es muss trotzdem einen Weg hinein geben.

Eine zweite Aufgabe steht neben der ersten: Wenn eine Person den Platz verlässt oder der Computer schläft, muss der Bildschirm sperren, und der gesperrte Bildschirm muss sagen, was zu tun ist.

Der Entwurf ist eine Kette kleiner Programme, von denen jedes eine Aufgabe erledigt und so wenig wie möglich vertraut. Das ganze Ereignis, Schritt für Schritt, erzählt [[when-you-log-in]]; dieses Kapitel erklärt jedes Glied der Kette und wo es liegt.

## Die Kette auf einen Blick {#chain}

| Teil | Datei | Läuft als | Aufgabe |
| --- | --- | --- | --- |
| `osyr-getty` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}} | root | entscheidet, wie sich Personen auf tty1 anmelden, startet greetd, überwacht es, fällt auf die Textanmeldung zurück |
| greetd | {{file:package/greetd/greetd.mk}} | root, dann die Person | der Anmelde-Daemon: spricht mit PAM und startet die Sitzung |
| `osyr-greeter` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} | `osyr-greeter` | der Bildschirm selbst: cage und foot, die Namensliste, das Passwortfeld |
| `login.py` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} | beide Seiten | was der Bildschirm und die Konsolen teilen: das Aussehen, die Worte, der greetd-Client |
| PAM-Stacks | {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} und andere | in greetd | prüfen das Passwort, zählen Fehlversuche, öffnen die Sitzung |
| `osyr-session` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} | die Person | das erste Programm der Sitzung: Hinweise, dann sway |
| `osyr-console` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} | die Person | das Fenster, das sway zuerst öffnet: Fragen beim ersten Start, dann der Assistent |
| der Sperrbildschirm | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py}}, swaylock | die Person | der Bildschirm bei Leerlauf oder Schlaf |

### Hier benutzte Wörter {#terms}

- **tty1** ist die erste Textkonsole. Bei OSYR wird dort die Anmeldung gezeigt, auch wenn das Bild darauf grafisch ist.
- **greetd** ist ein kleiner Anmelde-Daemon. Er zeichnet nichts: Ein getrenntes Programm (der „Greeter“) bittet ihn über einen lokalen Socket, jemanden anzumelden.
- **PAM** ist die Linux-Bibliothek, die die Prüfungen einer Anmeldung ausführt: eine Liste von Modulen in einer Datei unter `/etc/pam.d/`.
- **cage** ist eine minimale grafische Anzeige, die ein Programm im Vollbild zeigt. **foot** ist ein Terminal. Der Anmeldebildschirm ist ein Textprogramm, gezeichnet in [[glossary#foot|foot]] in [[glossary#cage|cage]].
- **sway** ist der Desktop ([[desktop]]); **swaylock** ist das Programm, das ihn sperrt.

## Entscheiden, wie man sich anmeldet: osyr-getty {#getty}

Auf einem normalen Linux zeigt ein Programm namens `agetty` „login:“ auf [[glossary#tty1|tty1]]. OSYR ändert das mit einem systemd-Drop-in, {{file:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/autologin.conf}}: Es führt `osyr-getty` anstelle von `agetty` aus, mit `Restart=always` und `RestartSec=0`, sodass systemd es sofort neu startet, wenn es endet. So kommt der Anmeldebildschirm zurück, nachdem sich eine Person abgemeldet hat.

`osyr-getty` ist ein Shell-Skript. Seine erste Entscheidung ist: **installiert oder nicht**. Die Festplatte gilt als installiert, wenn `/etc/osyr/install.conf` existiert oder `/etc/fstab` `/home` einbindet.

- Nicht installiert (der USB-Stick): Es führt `agetty --autologin osyr` aus. Das ist das alte Verhalten, unverändert.
- Installiert: immer ein Passwort, bei einer Person oder mehreren.

Für eine installierte Festplatte wählt es dann den Bildschirm (`screen_choice`): grafisch oder die Textanmeldung mit einem Grund. Die Textanmeldung wird gewählt, wenn die Kernel-Zeile `osyr.login=text` enthält, wenn bei diesem Start schon ein grafischer Fehler aufgetreten ist (`/run/osyr/greeter-failed`), wenn [[glossary#greetd|greetd]], der Greeter, cage, foot oder die Konfiguration fehlen, wenn das Konto `osyr-greeter` nicht existiert oder wenn niemand aufgelistet ist. Dieselben Entscheidungen lassen sich ausgeben, ohne etwas zu ändern: `osyr-getty --decide`, `--decide-screen`, `--people` und `--home` (die Tests und `osyr-hwtest` benutzen sie).

Wer aufgelistet wird, kommt aus `listed`, das `multiuser.people()` aufruft ([[people-and-homes#roles]]). Es liest nur `/etc/passwd` und `/etc/group`, nie das Innere eines Homes. Findet es niemanden (eine Maschine, deren Konten die Gruppe verloren haben), fällt es auf die Namen zurück, die `install.conf` in `ADMINS=` und `LOGIN_USER=` nennt.

:::why
Jeder Fehler endet in der einfachen Textanmeldung, nie in einer Konsole ohne Passwort und nie in einem ausgesperrten Computer. Deshalb ist `osyr-getty` ein Shell-Skript mit wenigen Abhängigkeiten: Es ist die letzte Verteidigungslinie, also muss es funktionieren, wenn Python-Programme, Grafik oder greetd es nicht tun.
:::

### Bevor der Bildschirm erscheint {#getty-before}

Für den grafischen Weg führt `graphical()` diese Schritte der Reihe nach aus:

1. Es wartet auf eine echte Grafikkarte, bis zu `GPU_WAIT` = 45 Sekunden (`gpu_ready`). Es überspringt den einfachen Framebuffer der Firmware (`simpledrm`, `efifb` ...), weil auf manchen Computern der echte Treiber ihn einige Sekunden später ersetzt und ein auf dem alten gezeichneter Bildschirm stirbt. Kommt nichts anderes, benutzt es den einfachen Framebuffer; gibt es gar keine Karte, gibt es auf (Code 2).
2. Es führt `sweep` aus: `osyr-homekey sweep` (begrenzt auf `SWEEP_WAIT` = 30 Sekunden) entfernt die Schlüssel aller, die nicht angemeldet sind ([[people-and-homes]]).
3. Es führt `close_homes` aus: Jeder Home-Ordner bekommt den Modus 0700, und auch die eigenen Ordner von OSYR darin werden geschlossen (`ownfolders.py`). In einem Home wird nichts gelesen.
4. Es schreibt die Namensliste nach `/run/osyr/login-users` (`write_users`).
5. Es entfernt die alten Marken für bereit, Sitzung und Wiederherstellung und startet greetd mit {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.

### Den Bildschirm überwachen {#getty-watch}

Dann bleibt `osyr-getty` und überwacht greetd. Es wartet auf die **Ready-Datei** des Bildschirms; ist der Bildschirm nach `SHOW_WAIT` = 180 Sekunden nicht erschienen, hält es greetd an. Danach prüft es alle 2 Sekunden, dass die Ready-Datei innerhalb von `STALE` = 60 Sekunden berührt wurde (der Bildschirm berührt sie alle 5 Sekunden, `HEARTBEAT` in `osyr-greeter`). Eine veraltete Datei bedeutet, dass der Bildschirm eingefroren ist: greetd wird angehalten. Solange eine Person angemeldet ist, existiert die **Sitzungsdatei** des Bildschirms, und die Überwachung pausiert. Kommt die Ready-Datei nach einer Sitzung zurück, werden die Homes der Personen erneut aufgeräumt und die Liste neu geschrieben.

Endet greetd oder wird es angehalten, zeichnet `osyr-getty` den Grund (`no-graphics-card`, `cannot-write-run`, `greetd-ended-N`, `screen-not-shown`, `screen-stopped`) in `/run/osyr/greeter-failed` auf, beendet die übrig gebliebenen Prozesse des Bildschirms (`loginctl terminate-user osyr-greeter`), setzt tty1 zurück in den Textmodus, gibt „the login screen is not available (why); log in here.“ (der Anmeldebildschirm ist nicht verfügbar (Grund); hier anmelden.) aus und führt `agetty` aus.

Es gibt einen Fall, der kein Fehler ist: **„Forgot your password?“** (Passwort vergessen?). Wählt die Person das, schreibt der Bildschirm seine Recover-Datei und endet. `osyr-getty` sieht das und führt die Wiederherstellungskonsole auf genau diesem tty aus, als root (`recover_console` in `login.py`, siehe unten). Danach beendet es sich, und systemd startet es neu, sodass der Bildschirm zurückkommt.

## greetd und seine Konfiguration {#greetd}

greetd wird von [[glossary#buildroot|Buildroot]] aus {{file:package/greetd/greetd.mk}} gebaut (Version 0.10.3, nur der Daemon, in Rust geschrieben). Seine Konfiguration, {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}, sagt Folgendes: das virtuelle Terminal 1 benutzen; den [[glossary#pam|PAM]]-Dienst `greetd` für die Sitzung der Person benutzen; `/usr/lib/osyr/osyr-greeter` als Benutzer `osyr-greeter` mit dem PAM-Dienst `greetd-greeter` ausführen. greetd ist kein eigener systemd-Dienst: `osyr-getty` startet es als Kindprozess.

### Das eigene Konto des Bildschirms {#greeter-account}

Der Anmeldebildschirm läuft als `osyr-greeter` (uid 970, `board/osyr/users.txt`): kein Passwort, kein Home, Shell `/bin/false`. Drei weitere Dateien schränken ihn ein:

- {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}}: greetd öffnet die Sitzung dieses Kontos, ohne etwas zu fragen, ruft aber trotzdem den Credential-Schritt von PAM auf. Der Stack gelingt nur für `osyr-greeter` (`pam_succeed_if.so user = osyr-greeter`), sodass sich auf diese Weise kein anderes Konto anmelden lässt.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/osyr-greeter.conf}}: kein IP-Netzwerk (`IPAddressDeny=any`), höchstens 400 MB Speicher und 128 Tasks, und nur Terminals, Grafik- und Eingabegeräte.
- {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf}}: legt `/run/osyr-greeter` an (Modus 0750), den Arbeitsordner des Bildschirms, und setzt jedes Home in `/home` auf den Modus 0700.

{{file:board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf}} setzt `KillUserProcesses=yes`: Endet eine Sitzung, bleibt nichts von diesem Benutzer am Laufen. Für den Benutzer des Bildschirms räumt das auf; für die Personen wirkt es neben `osyr-homekey close`, das ihre Programme selbst beendet, bevor es das Home sperrt ([[people-and-homes#sweep]]).

## Der Bildschirm: osyr-greeter {#greeter}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} ist eine Python-Datei mit drei Modi.

**Der Starter** (kein Argument, `launch`). Er wendet zuerst einen Filter auf seine eigenen Systemaufrufe an (`restrict_sockets` in `login.py`): Von da an können er und alles, was er startet, nur Unix- und Netlink-Sockets erzeugen, und `io_uring` wird abgelehnt. Über Netlink liest der Bildschirm den WLAN-Namen vom Kernel, ganz ohne IP-Netzwerk (`wifi_ssids`). Dann liest er das Aussehen, wählt das Tastaturlayout, fragt `osyr-gpu-probe`, ob die Grafikkarte funktioniert (wenn nicht, `WLR_RENDERER=pixman`, Zeichnen mit dem Prozessor), und startet `cage -d -s -- foot -c /etc/osyr/greeter/foot.ini ... osyr-greeter --screen`. Schlägt cage fehl, versucht er es noch einmal, mit dem Prozessor zeichnend (pixman): wenn es fehlschlug, bevor der Bildschirm erschien, oder wenn die Grafikkarte unter einem Bildschirm verschwand, der schon erschienen war. Die foot-Optionen tragen die Farben der Person; die Datei {{file:board/osyr/rootfs-overlay/etc/osyr/greeter/foot.ini}} enthält die Schrift, den Vollbildmodus und einen dunklen Ersatz.

**Der Bildschirm** (`--screen`, Klasse `Screen`). Er liest die Personen mit `login.login_users()`, zeigt das Logo als Sixel-Bild (eine Art, ein Bild in einem Terminal zu zeichnen), die Namen, das Passwortfeld, die Uhr, die Version und den Netzwerknamen. Mit den Pfeiltasten oder Tab wählt man einen Namen; Enter beim letzten Eintrag, „Forgot your password?“, beendet den Bildschirm absichtlich. Im Feld erscheint jedes Zeichen als Sternchen, und Esc geht zurück zur Liste. Bei Enter ruft `Screen.submit` `login.login()` auf und wartet nach dem dritten falschen Passwort (`login.backoff`: 5, 10, 15 ... höchstens 30 Sekunden, zusätzlich zur eigenen Verzögerung von PAM). Jeder Schritt geht ins Journal (Tag `osyr-greeter`), nie das Passwort.

Der Bildschirm liest die Liste der Personen alle `PEOPLE_EVERY` = 2 Sekunden neu: `screen` bekommt `login.login_users` als `people`, sodass eine mit `osyr people` hinzugefügte oder entfernte Person ohne Neustart des Computers erscheint oder verschwindet. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter#Screen.refresh_users}} behält die alte Liste, wenn die neue leer ist (so gibt es immer jemanden zum Anmelden) oder gleich. Wird die Person entfernt, deren Passwort gerade getippt wird, geht der Bildschirm zurück zur Liste; die Auswahl bleibt beim selben Namen. Kann die Liste nicht gelesen werden, steht das einmal pro Fehlerart im Journal, und die Liste bleibt, wie sie war.

**Die Vorschau** (`--preview THEME ACCENT LANG`): derselbe Bildschirm ohne greetd. {{file:scripts/login-preview.sh}} führt sie in einem Container aus, um die Bilder des Anmelde- und des Sperrbildschirms für die Dokumentation zu erzeugen (es braucht Docker und gehört nicht zum Image).

### Was der Bildschirm mit dem Rest teilt: login.py {#login-py}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} enthält, was der Bildschirm und die Textkonsolen beide brauchen. Abgesehen vom Logo-Bild, das mit Pillow gezeichnet wird, benutzt es nur die Standardbibliothek und OSYRs eigene Module.

- **Der Spiegel.** Der Bildschirm muss wie der Desktop der Person aussehen (Thema, Akzent, Sprache, Tastatur), darf aber nie ein Home einer Person lesen. Also kopiert die eigene Sitzung der Person vier Einstellungen in eine Systemdatei, `/var/lib/osyr/login-look.conf` (`MIRROR`). Das Programm {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync}} tut das bei jeder Anmeldung (`osyr-session` führt es im Hintergrund aus), und die Befehle des Aussehens rufen nach jeder Änderung `login.sync_later` auf. `sync` schreibt über den root-Helfer `osyr-settings-root login-look`, und `mirror_text` lehnt alles außerhalb der festen Listen ab, sodass nichts, was eine Person tippt, die Datei erreicht. `read_mirror` liest sie streng: Alles Unbekannte wird zum Standardwert. Vor der ersten Anmeldung nimmt `screen_look` die Sprache aus `/etc/locale.conf` und die Tastatur aus der Keymap der Konsole.
- **Die Worte.** `WORDS` enthält die Meldungen des Bildschirms in sieben Sprachen; `colours` enthält die Palette jedes Aussehens ([[desktop]]).
- **Der greetd-Client.** `Greetd` spricht mit dem Socket von greetd (`$GREETD_SOCK`): eine 4-Byte-Länge in der Byte-Reihenfolge der Maschine, dann JSON. `login()` führt einen Versuch aus: `create_session`, dann `post_auth_message_response` mit dem Passwort, dann `start_session` mit dem Befehl `/usr/bin/osyr-session --login`. Es gibt `ok`, `wrong` oder `error` zurück. Eine Frage, die dieser Bildschirm nicht beantworten kann (eine sichtbare Eingabeaufforderung, ein zweites Geheimnis), bricht die Sitzung ab.
- **Die Textkonsolen rund um eine Anmeldung** (siehe „Wenn mit dem Home oder dem Passwort etwas nicht stimmt“ unten).

## Die Prüfungen: die PAM-Stacks {#pam}

PAM-Stacks sind Listen von Zeilen; jede Zeile nennt ein Modul und sagt, was mit seiner Antwort geschehen soll. OSYR liefert diese:

| Datei | Benutzt von | Hinweis |
| --- | --- | --- |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} | der Sitzung der Person über den Anmeldebildschirm | die vollständige Prüfung, unten |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/login}} | der Textkonsole und der automatischen Anmeldung des Sticks | derselbe Stack wie `greetd` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}} | der eigenen Sitzung des Bildschirms | gelingt nur für `osyr-greeter` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/system-auth}} | `passwd`, `chpasswd` und den Shadow-Werkzeugen | schlichtes `pam_unix` |

Zwei Anmeldungen mit einem Stack bedeuten, dass sie immer gleich prüfen. In `greetd` und `login` ist die Reihenfolge:

1. **auth**: `pam_faillock preauth` (ist das Konto gesperrt?); wenn ja, führt `pam_exec` `osyr-login-locked` aus, und die Anmeldung hält an; dann prüft `pam_unix` das Passwort; ein falsches wird gezählt (`authfail`), ein richtiges löscht die Zählung (`authsucc`); dann behält `pam_osyr_home stash` das Passwort für den Sitzungsschritt im Speicher. Die Sprünge `[success=1 ...]` zählen Zeilen einer Art; die Tests rechnen sie nach (`tests/login_cases.py`).
2. **account**: nicht gesperrt oder abgelaufen; die Person ist in der Gruppe `osyr-people`; und `pam_osyr_home check` schaut auf ihre [[glossary#key-file|Schlüsseldatei]]. Eine fehlende lehnt die Anmeldung nicht ab: `check` besteht, `open` unten kann das Home nicht öffnen, und die Sitzung öffnet sich gesperrt (`osyr-session --locked-home` sagt das).
3. **password**: Für eine Person wird eine Passwortänderung über PAM verweigert (`pam_deny`), weil eine Änderung auch den Schlüssel des Homes neu umhüllen muss: Das tut allein `osyr-homekey`.
4. **session**: Limits, Umgebung (einschließlich der Sprache aus `/etc/locale.conf`), `pam_systemd` (registriert die Sitzung bei [[glossary#logind|logind]] und erzeugt `/run/user/<uid>`) und zuletzt `pam_osyr_home open`, das das Home entsperrt. Das Modul wird in [[people-and-homes]] erklärt.

{{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}} legt die Sperre fest: `deny = 10` falsche Passwörter innerhalb von `fail_interval = 900` Sekunden sperren das Konto für `unlock_time = 300` Sekunden. root wird nie gesperrt. Die Zählung liegt in `/run/faillock`, ein Neustart löscht sie also. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked}} gibt die Meldung „locked“ (gesperrt) in der Sprache der Person aus (aus dem Spiegel gelesen, nie aus dem Home), schreibt eine Zeile ins Systemprotokoll und endet immer mit 1.

## Die Sitzung: osyr-session und osyr-console {#session}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} ist ein Shell-Skript, das bei einer Anmeldung zweimal läuft.

- **`osyr-session --login`**: was greetd startet. Es liegt in `/usr`, nicht im Home der Person, kann also laufen, auch wenn sich das Home nicht geöffnet hat. Ist `OSYR_HOME_LOCKED=1` (vom PAM-Modul gesetzt), zeigt es den Hinweis „your home could not be opened“ (Ihr Home konnte nicht geöffnet werden) und endet. Dann führt seine Funktion `forced_change` die Schritte der ersten Anmeldung aus: Ist `OSYR_MUST_CHANGE=1` (ein Administrator hat das Passwort gemacht oder zurückgesetzt), ein eigenes Passwort der Person und ein eigener Wiederherstellungssatz (`forced_change_main`; es leer zu lassen oder die Versuche aufzubrauchen beendet die Sitzung); sonst, wenn die Erinnerungsdatei `~/.local/state/osyr/phrase-due` da ist, nur der noch geschuldete Satz (`phrase_due_main`, das die Sitzung nie beendet). Dann exportiert es `OSYR_MUST_CHANGE=done`, damit nichts doppelt läuft, und startet die Login-Shell der Person.
- **`osyr-session`** (aus `~/.bash_profile` auf tty1): liest die Sprache der Person, legt `~/.local/state/osyr` mit Modus 0700 an, aktualisiert die Shell-Dateien (`osyr-skel-sync`), startet `osyr-login-sync` und `osyr-notices show` im Hintergrund, wartet auf die Grafikkarte, führt `osyr-gpu-probe` aus (ohne brauchbaren 3D-Treiber setzt es `WLR_RENDERER=pixman`, weil die Threads des Prozessors vom Modell gebraucht werden) und startet `sway -c /etc/sway/config`. Scheitert sway mit „Found 0 GPUs“ oder „Failed to create renderer“, versucht es einmal erneut. Das Protokoll ist `~/.local/state/osyr/sway.log` (unten, „Ein Protokoll, das klein bleibt“). Wie es endet, steht unten in „Abmelden“.
- **`osyr-session --first-login`**: nur die Schritte der ersten Anmeldung, für eine Anmeldung auf einer **Textkonsole** (tty2, die serielle Leitung, die Textanmeldung von tty1). {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-home.sh}}, das `/etc/profile` vor den eigenen Dateien der Person liest, führt es aus, wenn das PAM-Modul `OSYR_MUST_CHANGE=1` gesetzt hat oder die Erinnerung `phrase-due` da ist; das Passwort leer zu lassen (oder Strg+D) meldet ab, wie auf dem Bildschirm. Strg+C und Strg+\ werden während dieser Schritte ignoriert (die Datei startet den Helfer aus einer Subshell, die sie ignoriert, dann `exec`): Eine Login-Shell, deren Kindprozess an Strg+C gestorben wäre, würde aufhören, `/etc/profile` zu lesen, und eine Shell liefern, die die Änderung übersprungen hätte. Hat das PAM-Modul `OSYR_HOME_LOCKED=1` gesetzt, gibt dieselbe Datei stattdessen den Hinweis „home could not be opened“ aus, wechselt nach `/` und lässt die Konsole offen, weil ein Administrator sie für Reparaturen brauchen kann. In einem grafischen Terminal (`WAYLAND_DISPLAY` gesetzt), in einer nicht interaktiven Shell oder sobald `OSYR_MUST_CHANGE=done` gilt, tut es nichts.

Beide Wege, `osyr-session --login` des Bildschirms (nach `forced_change`) und `osyr-home.sh` auf einer Textkonsole mit offenem Home (nach diesen Schritten, falls es welche gab), starten `osyr-user-units` im Hintergrund (unten).

#### Ein Protokoll, das klein bleibt: osyr-logcap {#logcap}

`sway.log` enthält die Ausgabe von sway und die Fehlerausgabe jedes Programms, das sway startet. Nach einem Aufwachen aus
dem Ruhezustand wurde ein Grafikfehler 18.567-mal wiederholt, 3,7 MB an einem Nachmittag. Deshalb startet
`osyr-session` sway über {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-logcap}} (Code in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logcap.py}}), in seiner Funktion `run_sway`:

- eine Zeile wird ohne ihren Zeitstempel und mit ausgeblendeten Zahlen verglichen (`key_of`); die ersten
  `REPEAT_FIRST` (5) Male wird sie so geschrieben, wie sie kam, danach nur gezählt, und eine Zeile „(the next line
  repeated, N more times so far: ...)“ wird geschrieben, wenn die Zählung 10, 100, 1000... erreicht, und am Ende „(a line repeated N more times in all: ...)“ für die übrigen;
- die Datei wächst ab `CAP` (1 MiB; eine Zeile mit dem Namen des Logs sagt es) nicht weiter; die letzten `TAIL_LINES` (200) Zeilen gehen in `sway.log.tail`
  weiter, das alle paar Sekunden und am Ende neu geschrieben wird, sodass das Ende einer langen Sitzung noch da ist;
- das Protokoll ist eine eigene Datei der Person (0600, nie über einen Link gefolgt); ein Schreibfehler stoppt das
  Protokoll, nie sway. SIGTERM, SIGHUP, SIGINT und SIGQUIT werden an sway weitergegeben.

Der Exit-Code ist der von sway, sodass die Wiederholungen oben weiter funktionieren. `osyr-logcap` legt eine
„bereit“-Datei an, sobald sway gestartet ist: Ein Fehler davor (der Helfer fehlt oder kann nicht laufen, oder Code 125,
das Protokoll ließ sich nicht öffnen) ist der des Helfers selbst, und `osyr-session` startet sway dann so, dass es die
Datei selbst schreibt, wie zuvor. Sobald sway gestartet ist, startet dieser Ausweg es nie ein zweites Mal.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} ist das, was sway in seinem ersten Fenster ausführt ([[desktop]]): Es startet `osyr-firstboot` und, wenn das fertig wurde, den Assistenten `osyr-chat` ([[assistant]]) in einer Schleife. Verlässt man den Assistenten, wird angeboten, mit Enter wieder zu öffnen oder mit `shell` in einem Terminal zu bleiben. Seit v0.76.0 wird verworfen, was vor diesem Angebot oder vor dem Öffnen einer Shell getippt oder eingefügt wurde (`drop_waiting`), und eine eingefügte Zeile wartet auf Enter.

### Die eigenen Dienste der Person: osyr-user-units {#user-units}

`pam_systemd` startet den systemd-Benutzermanager der Person (`systemd --user`) und wartet auf ihn, und erst danach
fügt `pam_osyr_home open` den Schlüssel des Homes hinzu, etwa drei Sekunden später. Wenn der Manager startet, liest er
seine Unit-Ordner und berechnet, was `default.target` will: Mit dem noch gesperrten Home kann er
`~/.config/systemd/user` nicht lesen. So waren die Dienste und Timer, die eine Person angelegt hatte, die Links von
`systemctl --user enable` (auch auf Units aus `/usr/lib/systemd/user`, etwa `osyr-call-ring` oder `osyr-sync.timer`),
jedes `osyr schedule` und `~/.config/environment.d` bei der Anmeldung unsichtbar, und eine mitgelieferte Unit, deren
Bedingung im Home nachsieht (`osyr-call.service`), wurde übersprungen. Gesehen auf einem Laptop am 17 Dec 2026: Zwei
aktivierte Units starteten erst nach einem `systemctl --user restart` von Hand.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-user-units}} (Code in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py}}) behebt das, sobald das Home offen ist. Es läuft als
die Person, nie als root, und nie, wenn `OSYR_HOME_LOCKED=1` gilt:

1. `systemctl --user daemon-reload`: Der Manager liest seine Ordner, die Links und `environment.d` neu.
2. `to_start` geht durch, was `default.target` nach sich zieht (Wants, Requires, Upholds), über jede Unit, die läuft
   oder noch auf ihren Start wartet, und behält jede Unit, die dieser Manager **nie** gestartet hat: inaktiv, kein
   Job in der Warteschlange und `InactiveExitTimestampMonotonic` gleich 0 (systemd behält diese Zeit über ein Neuladen
   hinweg).
3. Ein `systemctl --user start --no-block` für jede dieser Units, sodass eine Unit, die sich nicht einmal einreihen
   lässt (sie verlangt eine Unit, die es nicht gibt), allein scheitert. `names_of` liest die Namen und macht dabei die
   Anführungszeichen von systemd rückgängig: ein maskierter Name, etwa die Instanz einer Vorlage aus `systemd-escape`,
   kommt in doppelten Anführungszeichen mit verdoppeltem Backslash.
4. `wireplumber_state` repariert die Toneinstellungen. WirePlumber (das Programm, das die Audiogeräte wählt und ihre
   Lautstärken behält) startet mit dem Manager, bevor der Home-Ordner offen ist; es konnte
   `~/.local/state/wireplumber` nicht anlegen („Required key not available“) und versuchte es nicht erneut, sodass die
   Lautstärken, der Mikrofonpegel und das Standardgerät bei jeder Anmeldung vergessen wurden (gesehen auf einem Laptop
   mit v0.72, 22. Dezember 2026). Jetzt wird der Ordner hier angelegt (0700), und WirePlumber wird **einmal**
   (`--no-block`) neu gestartet, nur wenn das Journal seines aktuellen Laufs (seine `InvocationID`, gelesen von
   `journal_has_failure`) diesen Fehler zeigt (`WP_FAILED`). Kein Fehler im Journal: Es bleibt in Ruhe, sodass eine
   spätere Anmeldung im selben Start nie ein gesundes WirePlumber neu startet. Das WirePlumber des Anmeldebildschirms
   gehört einem anderen Konto und wird nicht angefasst.

Nichts startet doppelt: Eine Unit, die läuft, ein Oneshot, der schon lief, eine fehlgeschlagene Unit und eine, die
die Person angehalten hat, haben alle eine Zeit und bleiben unberührt. Ein einfaches
`systemctl --user start default.target` wurde getestet und verworfen: Es führte einen schon beendeten Oneshot erneut
aus und startete die neuen Timer nicht, weil `timers.target` schon aktiv war. Zwei Anmeldungen im selben Moment
wechseln sich über eine Sperre in `$XDG_RUNTIME_DIR/osyr` ab. Das Ergebnis ist eine Zeile `user-units` in `tools.log`
([[diagnostics]]); ein Fehler hält die Anmeldung nie auf. Aus dem Quellbaum gestartet, etwa von einem Test auf dem
Rechner eines Entwicklers, tut es nichts, außer der Test verlangt es (`OSYR_USER_UNITS_TREE=1`), und berührt so nie
den eigenen Manager des Entwicklers.

Es läuft einmal pro Anmeldung: die erste Anmelde-Shell exportiert `OSYR_USER_UNITS=started`, sodass ein
verschachteltes `bash -l` oder ein tmux-Fenster es nicht noch einmal startet, und `sudo -i` (root) startet es nie. Die
Zeile `user-units` in `tools.log` enthält nur Zählungen, etwa `ok OK "3 started, 0 failed, 0 skipped"`, oder
`partial PARTIAL`, wenn eine Unit scheiterte; skipped zählt Namen, die keine Unit-Namen sind, und ", walk cut" sagt,
dass die Grenze von 1000 Units den Durchlauf beendet hat. ", wireplumber restarted" (oder "restart_failed") kommt hinzu, wenn Schritt 4 es neu gestartet hat. Lässt sich OSYRs eigener Code nicht einmal laden, hinterlässt
das Programm trotzdem `user-units fail IMPORT` über `osyr-trace`. `osyr-call-ring` und `osyr-sync.timer` haben einen
Abschnitt `[Install]`, damit `enable` funktioniert, und bleiben für alle aus dank
{{file:board/osyr/rootfs-overlay/etc/systemd/user-preset/10-osyr.preset}}.

### Abmelden {#logout}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-logout}} (Code in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py#main}}) ist das, was Super+Umschalt+E ausführt ([[desktop]]), und man kann es auch im Launcher tippen (Super+D). Es fragt zuerst, in der Sprache der Person, mit dem Menü des Launchers (`osyr-menu`): „Cancel“ (Abbrechen) ist die erste Zeile, dann „Log out“ (Abmelden), dann die Titel der offenen Fenster (`windows()` liest den Baum von sway; höchstens `MAX_LISTED` = 8, dann „and N more“ (und N weitere)), weil ihre ungespeicherte Arbeit verloren geht. Escape oder „Cancel“ ändert nichts. Bei „Log out“ lässt `close_browser()` zuerst OSYR Browser seine Fenster der Reihe nach schließen, solange sie noch einen Bildschirm haben, damit sie beim nächsten Mal zurückkommen können ([[the-box#other-browser-quit]]): Es wartet höchstens 15 Sekunden, gar nicht, wenn dieser Browser nicht läuft, und ein Fehler wird ins Protokoll geschrieben (`BROWSER_STILL_RUNNING`, `BROWSER_QUIT_FAILED`), hält aber das Abmelden nie auf. Seit v0.76.0 ist die im Folgenden genannte Markierungsdatei schon vorher geschrieben (`mark()`), damit nicht als geschlossen aufgezeichnet wird, was sich schließt. Dann schreibt `leave()` eine Markierungsdatei, `$XDG_RUNTIME_DIR/osyr/logout` (Modus 0600, nie über einen Link), und führt `swaymsg exit` aus; nimmt sway es nicht an, wird die Markierung wieder entfernt, und ein Hinweis sagt, dass die Sitzung noch offen ist. Ein fehlgeschlagenes `exit` gilt trotzdem als angenommen, wenn sway gleich danach nicht mehr antwortet (`sway_answers()` fragt bis zu dreimal `swaymsg -t get_version`): sway endet oft, bevor es seine Antwort auf `exit` sendet, und ohne das würde die Markierung entfernt, obwohl die Sitzung endete. `osyr-logout --now` überspringt die Frage. Außerhalb des Desktops lehnt es ab (Exit 2, `NOT_IN_DESKTOP`).

Wenn sway endet, entscheidet `osyr-session`, was geschehen ist. Es entfernt jede alte Markierung, bevor sway startet, und misst, wie lange sway lief:

| Wie sway endete | Was `osyr-session` tut |
| --- | --- |
| die Markierung ist da (eine echte Datei, kein Link) | die Person hat sich abgemeldet: Es beendet sich |
| Exit-Code 0 nach mindestens `QUICK` = 10 Sekunden (`OSYR_SESSION_QUICK`): von Hand getipptes `swaymsg exit`, logind beendet die Sitzung | dasselbe: Es beendet sich |
| auf einem installierten Computer (`/etc/osyr/install.conf` ist da): sway lief mindestens 10 Sekunden und scheiterte dann (ein Absturz) | es meldet „the desktop stopped“ mit dem Pfad des Protokolls, schreibt eine Spur (`session crash-end`), wartet 5 Sekunden und beendet sich: Die Sitzung endet, das Home wird gesperrt und der Anmeldebildschirm kommt zurück |
| sway ließ sich nicht starten oder endete innerhalb von 10 Sekunden, oder jeder Fehler auf dem USB-Stick | eine Shell auf tty1 mit dem Pfad des Protokolls und „Type 'exec osyr-session' to retry“ (Tippen Sie 'exec osyr-session' zum erneuten Versuch), der einzige Weg zur Reparatur, nie eine Anmeldeschleife |

Ein Desktop, der ohne `osyr-logout` endete (die zweite und dritte Zeile), hat den Browser nicht zuerst geschlossen. Dieser
Browser beendet sich dann selbst und schreibt seine offenen Fenster auf, deshalb wartet `osyr-session` auf ihn (`browser_quit`,
höchstens dieselben 15 Sekunden), bevor es sich beendet, weil das Ende der Sitzung jedes Programm sofort stoppt. Nach
`osyr-logout` wartet es kein zweites Mal. Wird der Computer ausgeschaltet oder neu gestartet, erledigt das eine Systemunit,
bevor die Sitzungen gestoppt werden ([[the-box#other-browser-quit]]).

Da `~/.bash_profile` `osyr-session` mit `exec` gestartet hat, beendet sein Ende die Anmeldung: PAM schließt die Sitzung (`osyr-homekey close` beendet die Programme der Person und entfernt den Schlüssel des Homes, außer sie hat eine andere Sitzung offen, [[people-and-homes#sweep]]), und greetd zeigt wieder den Anmeldebildschirm, was `osyr-getty` daran sieht, dass die Ready-Datei zurückkommt (siehe „Den Bildschirm überwachen“). Auf dem USB-Stick startet die automatische Anmeldung den Desktop wieder.

Ein Absturz auf einem installierten Computer beendet die Sitzung, denn eine Shell auf tty1 mit offenem Home wäre ein Weg um den Sperrbildschirm herum (ein sway, das unter swaylock abstürzt). Ein Desktop, der nie hochkam, bekommt weiterhin die Shell, weil sie der einzige Weg zur Reparatur vom Bildschirm aus ist; es ist keine Schleife, denn der Anmeldebildschirm fragt wieder ein Passwort. Auf dem USB-Stick bekommt jeder Fehler die Shell: Seine automatische Anmeldung würde einen abstürzenden Desktop immer wieder starten. Vor v0.60.0 führte Super+Umschalt+E `swaymsg exit` aus und ließ immer eine Shell auf tty1 zurück, angemeldet, für wer als Nächstes kam.

## Wenn mit dem Home oder dem Passwort etwas nicht stimmt {#consoles}

Vier kleine Textbildschirme liegen in `login.py`, in der Sprache des Bildschirms, als einfache Terminalprogramme (`Console` liest eine Antwort mit Zeitlimit und bei Geheimnissen ohne Echo; das Echo wird abgeschaltet, bevor die Frage erscheint, sodass das nach ihrem Erscheinen Getippte weder angezeigt wird noch verloren geht):

| Bildschirm | Gestartet von | Wann | Was er tut |
| --- | --- | --- | --- |
| `locked_main` | `osyr-session --locked-home` | das Home hat sich nicht geöffnet | sagt das und wartet auf Enter; die Sitzung endet |
| `forced_change_main` | `osyr-session` | das Passwort wurde von einem Administrator gesetzt (`OSYR_MUST_CHANGE=1`) | fragt das aktuelle und das neue Passwort (zweimal; dasselbe noch einmal wird abgelehnt, `SAME_PASSWORD`), ruft dann `osyr-homekey passwd` auf, zeigt dann den eigenen neuen Wiederherstellungssatz der Person und fragt zwei Gruppen zurück (`own_phrase_step`, [[people-and-homes#must-change]]); 5 Versuche |
| `phrase_due_main` | `osyr-session` | ein noch geschuldeter Wiederherstellungssatz (`phrase-due`) | fragt das Passwort, `osyr-homekey recovery` erzeugt einen neuen Satz, der gezeigt und zurückgetippt wird; leer gelassen, kommt er bei der nächsten Anmeldung wieder; 3 Versuche; beendet die Sitzung nie |
| `recover_console` | `osyr-getty`, als root | „Forgot your password?“ | fragt den Namen, den Wiederherstellungssatz und ein neues Passwort und ruft `osyr-homekey recover` auf; 3 Versuche |

Bevor es jemanden wiederherstellt, fragt `recover_account_ok` den Konto-Stack `osyr-recover` von PAM ({{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, [[people-and-homes]]), ob das Konto überhaupt wiederhergestellt werden darf, über die C-Bibliothek mit `ctypes`. Nach einer erfolgreichen Wiederherstellung löscht `reset_faillock` die Fehlerzählung, damit die falschen Versuche mit dem vergessenen Passwort das neue nicht aussperren. Geheimnisse gehen nur an die Standardeingabe des Helfers und werden nie protokolliert.

## Der Sperrbildschirm {#lock}

Dasselbe Aussehen wird wieder benutzt, wenn der Bildschirm sperrt. Das Sperren geschieht in drei Lagen:

| Wann | Wer fragt | Datei |
| --- | --- | --- |
| Leerlaufzeit (standardmäßig 20 Minuten) | `swayidle`, von `osyr-idle` gestartet | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} ([[desktop]]) |
| eine Taste oder die Sperre von logind (der Deckel, `loginctl lock-session`) | `osyr-idle lock-now` (Super+Strg+L), `osyr-idle lock-fast` | dieselbe |
| vor jedem Schlaf | `osyr-sleep-lock`, von systemd ausgeführt | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock}} |

Alle drei enden gleich: `osyr-idle` führt `osyr-lockimage` aus, dann `swaylock` mit dem Aussehen der Person ({{file:board/osyr/rootfs-overlay/etc/swaylock/config}} für das dunkle Standardaussehen; andere Aussehen haben ihre Datei in `/etc/osyr/theme/`). `swaylock` wird aus {{file:package/swaylock/swaylock.mk}} gebaut (Version 1.8.6, PAM aktiviert).

**Das Bild.** swaylock zeichnet einen Ring, aber keinen Text. Um der Person zu sagen, was zu tun ist, ruft {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage}} `lockscreen.render` auf ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py#render}}), das mit Pillow ein Bild im Layout des Anmeldebildschirms zeichnet: das Logo, den Namen der Person, den Platz des Rings, „Locked · Type your password and press Enter.“ (Gesperrt · Passwort tippen und Enter drücken.) und eine untere Zeile mit der Version, der Sperrzeit und dem Netzwerk. Der Text steht in sieben Sprachen (`WORDS`). Es zeigt nichts Privates. Die Zeit ist der Moment des Sperrens, keine Live-Uhr, und es sagt das auch („Locked at 14:32“, gesperrt um 14:32). Schlägt das Zeichnen fehl, sperrt `osyr-idle` ohne das Bild: Eine Sperre wartet nie auf ein Bild.

:::why
Man könnte swaylock patchen, damit es eine Uhr und Text zeichnet. Die Begründung des Moduls selbst, es nicht zu tun: swaylock ist das Programm, das die Sitzung bewacht, ein Patch darin (C-Code) riskiert also, die Person vor einem Bildschirm zurückzulassen, in den sie nicht hineinkommt. Ein getrenntes Bild, von einem kleinen Python-Programm gemacht und von einem unveränderten swaylock gezeigt, hält den Wächter klein. Der Preis ist, dass die Uhr nicht live ist.
:::

**Ist gesperrt?** `lockscreen.is_locked` schlägt geschlossen fehl: Es sagt „gesperrt“, wenn die Markierungsdatei `$XDG_RUNTIME_DIR/osyr/locked` existiert, wenn ein swaylock dieser Person läuft oder wenn es es nicht feststellen kann. Der Screenreader ([[desktop]]) benutzt es, damit er nie vorliest, was hinter der Sperre liegt.

**Vor dem Schlaf sperren.** Der eigene Haken „before sleep“ von swayidle kann hier nicht funktionieren: Ohne polkit gibt logind der Person keinen Schlaf-Inhibitor, sodass die Sperre früher erst nach dem Aufwachen kam. Stattdessen läuft {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service}} als root vor `sleep.target` (hereingezogen von {{file:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/osyr-sleep-lock.conf}}). Das Programm findet jedes sway einer Person (uid 1000 oder mehr), bittet jedes, als diese Person `osyr-idle sleep-lock` auszuführen, und wartet, bis swaylock seine Ready-Datei schreibt, während ein swaylock dieses Desktops läuft (`Desktop.locked`). Kann sway nicht gefragt werden, benutzt es `loginctl lock-sessions`. Es wartet höchstens `WAIT` = 8 Sekunden (`OSYR_SLEEP_LOCK_WAIT`); dann schläft der Computer trotzdem, und das Journal sagt „screen NOT locked“ (Bildschirm NICHT gesperrt): Ein Laptop bei 3 % darf nicht wach sterben.

## Wenn der Speicher ausgeht {#memory}

Wenn einem Laptop der Speicher ausgeht, beendet der Kernel das Programm mit der höchsten Punktzahl: seine Größe plus
sein `oom_score_adj`. Auf einem Laptop mit 7 GB und sieben Browser-Tabs beendete er einmal den Ton und den
Nachrichtenbus der Sitzung vor der großen Webseite, die den Speicher belegte, weil systemd jedem Benutzerdienst 200
gibt. Jetzt hat jede Art von Programm ihren Platz, festgehalten in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memorder.py}}: zuerst OSYR Browser (800, das setzt sein Starter, wie die Engine des Diagrammeditors und das Embedding-Modell), dann die Box (700), die Modelle (600 und
500), die gewöhnlichen Benutzerdienste und was die Person oder der Assistent startet (100), die Systemdienste (0) und zuletzt die Sitzung (-100) und die
Bildschirmsperre (-200). Der Browser schreibt beim Start 0 für seinen eigenen Hauptprozess, deshalb bekommt er seine
800 ein zweites Mal, sobald er läuft: der Browser der Person vom Native Host der Erweiterung
([[falken-apps#firefox]]), die Kopie des Diagramm-Editors von einem kleinen Programm des Editors
([[falken-apps#drawio]]). Spätere Änderungen durch den Browser selbst sind per Richtlinie abgeschaltet.

Ein Programm darf seinen Wert erhöhen und ihn nur bis zu einem Boden senken, den root einem seiner Eltern gab. Deshalb
werden die Böden von der Systemseite gesetzt: die Anmeldung auf tty1 auf -200 ({{dir:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/}}), der Benutzer-Manager der
Person auf -100 ({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-memorder.conf}}), der Standardwert der Benutzerdienste auf 100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user.conf.d/}}) und der Nachrichtenbus, PipeWire und
WirePlumber auf -100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user/}}). `osyr-session` setzt sway vor dem Start auf -100, und `osyr-idle` setzt swaylock auf -200.
Wird swaylock trotzdem beendet, hält sway den Bildschirm gesperrt, und `osyr-idle` startet eine neue Sperre, die die
Sperre übernimmt.

Alles, was sway startet, erbt dessen -100; deshalb heben sich die Programme, die die Person oder der Assistent startet, beim Start auf 100 (`memorder.at_least`): das Terminal (`osyr-term`, außer dem, in dem der Chat läuft), der Starter (`osyr-menu`), jeder `osyr`-Befehl, die Befehlszeilen des Assistenten und die Falken-Anwendungen. Ein außer Kontrolle geratenes Programm wird so vor den Modellen und der Sitzung beendet, nie danach.

**systemd-oomd**, das handeln kann, bevor der Kernel wählen muss, behält seine Grenzwerte in {{dir:board/osyr/rootfs-overlay/etc/systemd/oomd.conf.d/}} (Swap zu 90 % voll oder 40 % der Zeit 15 Sekunden lang auf Speicher wartend) für Units, die überwacht werden wollen. Keine Unit von OSYR verlangt das, also wählt der Kernel. Die Datei `oom.txt` des Problemberichts ([[diagnostics#diag]]) nennt, was einer der beiden beendet hat.

## Was das schützt und was nicht {#limits}

- Der Anmeldebildschirm kann kein Home lesen und hat kein IP-Netzwerk; sein Aussehen stammt aus einer Systemkopie von vier Einstellungen.
- Falsche Passwörter werden von faillock begrenzt (10 in 15 Minuten, 5 Minuten Wartezeit) und von den eigenen Wartezeiten des Bildschirms.
- Ein Fehler der grafischen Anmeldung endet immer in einer Textanmeldung mit Passwort, nie in einer offenen Konsole.
- Der USB-Stick hat **kein Passwort**: Seine eine Person wird automatisch angemeldet. Das ist Absicht (siehe [[people-and-homes]]).
- Die faillock-Zählung liegt in `/run`, ein Neustart des Computers löscht sie also.
- Die Sperre vor dem Schlaf wartet höchstens 8 Sekunden. Antwortet sway nicht rechtzeitig, schläft der Computer ungesperrt, und nur das Journal hält es fest.

Der ganze Weg als eine Geschichte: [[when-you-log-in]]. Der Desktop, der am Ende startet: [[desktop]].
