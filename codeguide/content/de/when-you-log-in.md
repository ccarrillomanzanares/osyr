---
id: when-you-log-in
title: Was passiert, wenn man auf dem Anmeldebildschirm sein Passwort tippt
summary: Schritt für Schritt von der Liste der Namen bis zum Desktop: osyr-getty, greetd, der in einem Terminal gezeichnete Bildschirm, die PAM-Prüfungen, der Schlüssel des Homes auf dem Weg zum Kernel und osyr-session, das sway startet.
commit: acdc79aa
---

Dieser Ablauf ist die alltägliche Anmeldung auf einem **installierten** OSYR: Der Computer ist gestartet, das verschlüsselte `/home`-Volume
ist offen, und der Anmeldebildschirm zeigt die Personen des Computers. (Auf dem USB-Stick gibt es kein Passwort: Seine einzige
Person wird automatisch angemeldet, Schritt 1 unten.) Die fett gesetzten Namen sind die Programme, die in jedem Schritt handeln.

## Bevor man eine Taste berührt {#before}

1. **osyr-getty** läuft auf der ersten Konsole, [[glossary#tty1|tty1]], anstelle des üblichen `agetty`
   (`getty@tty1.service.d/autologin.conf` startet es). Es entscheidet, wie sich Personen anmelden: auf dem USB-Stick eine automatische
   Anmeldung als `osyr`; auf einer installierten Festplatte immer ein Passwort. Siehe {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}.
2. Es wartet bis zu 45 Sekunden auf eine echte Grafikkarte (`gpu_ready`): Auf einem langsamen Computer kann die Karte erst auftauchen, nachdem die
   Anmeldung begonnen hat.
3. Es führt `osyr-homekey sweep` aus, das aus dem Kernel den Schlüssel jeder Person entfernt, die nicht angemeldet ist, und
   dafür sorgt, dass jeder Home-Ordner den Modus 0700 hat (`close_home`). Nichts hier liest in einem Home.
4. Es schreibt die Liste der Personen nach `/run/osyr/login-users`, nur aus `/etc/passwd` und `/etc/group` gelesen, und startet
   **greetd** mit {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.
5. [[glossary#greetd|greetd]] startet den Bildschirm, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}, als das Konto
   `osyr-greeter`: ein Konto ohne Passwort, ohne Home und ohne Netzzugriff. Der Bildschirm legt zuerst einen Filter auf seine
   eigenen Systemaufrufe (`restrict_sockets` in `login.py`), startet dann **cage** (eine grafische Anzeige mit einem einzigen Fenster) mit dem
   **foot**-Terminal im Vollbild und zeichnet darin den Anmeldebildschirm: das Logo, die Uhr, die Liste der Namen. Seine
   Farben, Sprache und Tastatur kommen aus `/var/lib/osyr/login-look.conf`, einer Kopie, die die letzte Sitzung geschrieben hat; der Bildschirm
   liest nie das Home von irgendjemandem. Die Liste der Namen wird alle 2 Sekunden neu gelesen, sodass eine inzwischen hinzugefügte oder entfernte Person sofort erscheint ([[login-and-session#greeter]]).
6. Der Bildschirm berührt alle 5 Sekunden eine „ready“-Datei. **osyr-getty** beobachtet sie: Erscheint der Bildschirm nicht
   innerhalb von 3 Minuten oder antwortet er 60 Sekunden lang nicht mehr, stoppt es greetd und gibt stattdessen die einfache Textanmeldung. Es
   gibt immer einen Weg hinein.

## Man wählt seinen Namen und tippt sein Passwort {#type}

7. Man wählt seinen Namen mit den Pfeiltasten oder Tab und drückt Enter (bei nur einer Person geht der Bildschirm direkt zum
   Passwort). Jedes Zeichen erscheint als ein Sternchen.
8. Beim Drücken von Enter ruft der Bildschirm `login()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#login}} auf.
   Es spricht mit greetd über einen lokalen Socket mit kleinen JSON-Nachrichten: `create_session` mit dem Namen, dann, wenn greetd
   nach dem Geheimnis fragt, `post_auth_message_response` mit dem Passwort. Der Bildschirm vergisst das Passwort gleich danach.

## Die Prüfungen: PAM {#pam}

greetd gibt das Passwort an [[glossary#pam|PAM]] weiter, die Linux-Bibliothek, die die in
{{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} aufgeführten Prüfungen ausführt. Das `login` der Konsole nutzt dieselbe Liste.

9. **auth**, der Reihe nach:
   - `pam_faillock.so preauth`: Ist dieses Konto nach zu vielen falschen Passwörtern gesperrt? Wenn ja,
     gibt **osyr-login-locked** den Grund in der Sprache der Person aus, und die Anmeldung stoppt. Die Grenzen stehen in
     {{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}}: 10 falsche Passwörter innerhalb von 15 Minuten sperren das
     Konto für 5 Minuten.
   - `pam_unix.so` vergleicht das Passwort mit `/etc/shadow`. Ein falsches wird gezählt (`pam_faillock.so authfail`), und
     greetd antwortet `auth_error`. Der Bildschirm sagt das und wartet nach dem dritten falschen Passwort vor dem nächsten Versuch
     (`backoff` in `login.py`: 5, 10, 15 ... bis zu 30 Sekunden).
   - `pam_faillock.so authsucc` setzt die Zählung zurück.
   - `pam_osyr_home.so stash` behält eine Kopie des Passworts im Speicher von PAM für Schritt 13
     (`pam_sm_authenticate` in {{file:package/osyr-pam-home/src/pam_osyr_home.c}}). Die Kopie wird auf jedem Pfad gelöscht.
10. **account**: Das Konto ist nicht gesperrt oder abgelaufen; man ist Mitglied von `osyr-people` (ein Systemkonto bekommt nie
    einen Desktop); und `pam_osyr_home.so check` führt `osyr-homekey check` aus, das die [[glossary#key-file|Schlüsseldatei]] der Person ansieht
    ([[people-and-homes#key-file]]). Eine fehlende oder beschädigte Schlüsseldatei stoppt die Anmeldung hier nicht: Die Sitzung
    öffnet sich gesperrt und sagt das (Schritt 13).
11. Der Bildschirm bittet greetd, mit dem Befehl `/usr/bin/osyr-session --login` `start_session` auszuführen, schreibt seine „session“-
    Datei (damit osyr-getty aufhört, ihn zu beobachten), sagt, dass es startet, und endet.

## Das Home öffnet sich {#open}

12. greetd öffnet nun die Sitzung. Die **session**-Schritte von PAM laufen: Limits, Umgebung, die Sprache der Person aus
    `/etc/locale.conf`, dann `pam_systemd.so`, das die Sitzung bei [[glossary#logind|logind]] anmeldet (dem Teil von systemd, der
    weiß, wer wo angemeldet ist) und den Laufzeitordner `/run/user/<uid>` anlegt.
    Außerdem startet es den eigenen Dienstmanager der Person (`systemd --user`), der seine Liste der Dienste jetzt
    liest, solange das Home noch gesperrt ist: Was dort aktiviert wurde, ist noch nicht sichtbar (Schritt 14 holt das
    nach).
13. Zuletzt führt `pam_osyr_home.so open` **osyr-homekey open** aus und schreibt das behaltene Passwort auf dessen Standardeingabe. In
    `cmd_open` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_open}}) macht der Helfer Folgendes:
    - prüft das Konto erneut;
    - entsiegelt den Schlüssel des Homes mit dem Passwort ([[glossary#argon2id|argon2id]], dann ChaCha20-Poly1305: etwa 2 Sekunden, mit Absicht);
    - prüft, dass die Kennung des Schlüssels zur Schlüsseldatei und zur eigenen Verschlüsselungsrichtlinie des Homes passt (`give_key`);
    - fügt den Schlüssel dem Kernel hinzu. Ab diesem Moment können die Dateien in `/home/<you>` gelesen werden.

    Schlägt irgendetwas davon fehl, öffnet sich die Sitzung trotzdem, aber mit `OSYR_HOME_LOCKED=1`, und Schritt 14 zeigt eine Meldung statt
    des Desktops.

## Der Desktop startet {#desktop}

14. **osyr-session --login** läuft aus `/usr`, nicht aus dem Home der Person
    ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}}). Bei einem gesperrten Home zeigt es „your home could not be
    opened“ (das Home konnte nicht geöffnet werden), wartet auf Enter und beendet die Sitzung. Hat ein Administrator das Passwort gesetzt (`OSYR_MUST_CHANGE=1`), fragt es
    zuerst nach einem neuen, nicht demselben wie zuvor, und zeigt dann den neuen eigenen [[glossary#recovery-phrase|Wiederherstellungssatz]] der Person, den sie teilweise zurücktippen muss
    (`forced_change_main`, [[people-and-homes#must-change]]); von da an öffnen das Passwort und der Satz
    des Administrators das Home nicht mehr (der eigene Schlüssel des Homes bleibt derselbe: [[people-and-homes#limits]]). Ist noch ein Satz aus einer solchen abgebrochenen ersten Anmeldung offen, fragt es nur
    danach. Dann startet es die Login-Shell.
    Davor lässt **osyr-user-units** im Hintergrund den Dienstmanager seine Liste neu lesen, jetzt, da das Home offen
    ist, und starten, was aktiviert ist und nie gestartet wurde: eigene Dienste und Timer, `osyr schedule`, das Warten
    auf Anrufe, falls eingeschaltet (`to_start` in
    {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#to_start}}, [[login-and-session#user-units]]).
    Es legt auch den Ordner an, in dem WirePlumber die Lautstärken und Audiogeräte behält, und startet WirePlumber
    einmal neu, wenn es an diesem Ordner scheiterte, weil es startete, bevor das Home offen war
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#wireplumber_state}}).
15. Die Shell liest `~/.bash_profile` (ausgeliefert in {{file:board/osyr/rootfs-overlay/usr/share/osyr/skel/.bash_profile}}),
    das auf tty1 `osyr-session` erneut startet, diesmal für den Desktop. Es liest die Sprache, aktualisiert die Shell-
    Dateien (`osyr-skel-sync`), kopiert das Aussehen im Hintergrund auf den Anmeldebildschirm (`osyr-login-sync`), wartet auf die
    Grafikkarte, wählt einen Renderer und startet **sway** mit {{file:board/osyr/rootfs-overlay/etc/sway/config}},
    dessen Ausgabe in einem Protokoll landet, das nicht unbegrenzt wachsen kann (`osyr-logcap`, [[login-and-session#logcap]]).
16. [[glossary#sway|sway]] startet die Leiste, die Benachrichtigungen, den Zwischenablage-Beobachter, den Dienst, der sich die Anordnung der Bildschirme merkt ([[desktop#screens]]), den Dienst, der die Fenster der letzten Sitzung wieder öffnet (`osyr ui restore watch`, [[desktop#restore]]), den Fensterumschalter von Alt+Tab (`osyr-switcher`, [[desktop#switcher]]) und die Tab-Leiste des Browsers (`osyr-tabbar`, [[falken-apps#tabbar]]), zeigt einen Hinweis, wenn der andere Browser nicht aktuell gehalten werden konnte ([[the-box#other-browser]]), und öffnet `osyr-console` auf dem ersten Arbeitsbereich:
    die Fragen des ersten Starts, wenn es die erste Anmeldung ist, dann den Assistenten ([[desktop]], [[assistant]]).

## Beim Abmelden {#logout}

17. Man drückt Super+Shift+E (oder tippt `osyr-logout` im Starter). **osyr-logout**
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py}}) listet die offenen Fenster auf, denn deren nicht gespeicherte Arbeit
    geht verloren, mit „Cancel“ zuerst. Wählt man „Log out“, schreibt es eine Markierung nach `$XDG_RUNTIME_DIR/osyr/`, damit Fenster, die sich von da an schließen, nicht als geschlossen aufgezeichnet werden; dann schließt es den anderen Browser, Firefox, ordentlich, falls er offen ist, damit seine Fenster beim nächsten Mal zurückkommen können (höchstens 15 Sekunden, [[the-box#other-browser-quit]]), und sagt sway, es solle sich beenden.
18. sway endet. **osyr-session** findet die Markierung und beendet sich, statt eine Shell auf tty1 zu hinterlassen (eine Shell bleibt nur dann,
    wenn sway nicht starten konnte, oder nach jedem Fehler auf dem USB-Stick; auf einem installierten Computer beendet ein
    abstürzender Desktop die Sitzung genauso). Es wurde mit `exec` gestartet, sodass die Anmeldung mit ihm endet. Dann
    führt `pam_osyr_home.so` **osyr-homekey close** aus. Hat man keine andere Sitzung offen, bittet es die übrigen Programme,
    sich zu beenden, gibt ihnen bis zu 5 Sekunden, tötet, was übrig ist, und entfernt den eigenen Schlüssel aus dem Kernel: Das Home ist
    gesperrt, bevor das Anmeldeprogramm endet ([[people-and-homes#sweep]]). greetd zeigt wieder den Anmeldebildschirm, und osyr-getty führt den Aufräumlauf noch einmal aus, falls etwas übrig geblieben ist.
    Siehe [[login-and-session#logout]].

:::why
Jedes Programm hier macht eine kleine Aufgabe und hält so wenig wie möglich. Der Bildschirm hat keine Privilegien und sieht nie das
Home; greetd und PAM, die Standard und gut geprüft sind, entscheiden, ob das Passwort stimmt; das PAM-Modul trägt nur das
Passwort von einem Schritt zum nächsten; und das eine Programm, das Schlüssel handhabt, `osyr-homekey`, bekommt das
Passwort erst, nachdem alle Prüfungen bestanden sind. Geht der grafische Teil kaputt, funktioniert die Textanmeldung aus Schritt 6 weiterhin.
:::

Die Bausteine ausführlicher: [[login-and-session]] und [[people-and-homes]]. Was geschieht, wenn man das Passwort vergessen hat:
[[when-you-forget-your-password]].
