---
id: people-and-homes
title: Personen, verschlüsselte Homes und Wiederherstellung
short: Personen & Homes
summary: Wie ein Computer mehreren Personen dient: Konten und Administratoren, ein mit dem eigenen Schlüssel jeder Person verschlüsselter Home-Ordner, wie die Anmeldung ihn öffnet, der Wiederherstellungssatz und wie beide System-Slots dieselben Personen kennen.
commit: 4d608411
---

## Warum es diesen Baustein gibt {#why}

Bis zur Version 0.60 hatte OSYR ein einziges Konto namens `osyr`, und alles war dafür geschrieben. Ein Haushalt teilt sich oft einen Computer, deshalb kann ein installiertes OSYR seit v0.60.0 mehrere **Personen** haben. Jede hat einen Namen, ein Passwort und einen Home-Ordner, den die anderen nicht lesen können.

Zwei Ideen prägen den Code:

- **Ein Home öffnet sich nur mit dem Passwort seiner Person.** Die Dateien in `/home/<Name>` sind mit einem Schlüssel verschlüsselt, der nur in versiegelter Form gespeichert ist. Das Anmeldepasswort entsiegelt ihn. Niemand sonst hat eine Kopie, nicht einmal ein Administrator.
- **Der Assistent verwaltet nie Personen.** Eine Person hinzuzufügen, zu entfernen oder ein Passwort zurückzusetzen, tut eine Person, in einem Terminal, mit dem Passwort eines Administrators. Der Assistent darf nur auflisten, wer den Computer benutzt.

Der USB-Stick ändert sich nicht: Er hat weiterhin eine Person, `osyr`, ein einfaches (unverschlüsseltes) Home und eine automatische Anmeldung. Mehrere Personen brauchen ein auf einer Festplatte installiertes OSYR ([[install-and-first-start]]).

## Personen und Administratoren {#roles}

Eine **Person** ist ein gewöhnliches Linux-Konto, das Mitglied der Gruppe `osyr-people` ist, mit einer Benutzernummer (uid) zwischen 1000 und 59999 und einem Home mit Modus 0700 (nur sein Besitzer darf eintreten). Ein **Administrator** ist eine Person, die auch in der Gruppe `wheel` ist. Diese Regeln stehen einmal, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py}} (`GROUP`, `ADMIN_GROUP`, `FIRST_UID`, `LAST_UID`), und jedes andere Programm liest sie von dort. Die Funktion {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#people}} listet die Personen direkt aus `/etc/passwd` und `/etc/group` auf; sie schaut nie in ein Home. Die feste Nummer der Gruppe steht in {{file:board/osyr/users.txt}}.

Nur ein Administrator kann Personen hinzufügen oder entfernen, das System aktualisieren und die Modelle ändern. Es gibt immer mindestens einen Administrator: Den letzten zu entfernen oder herabzustufen wird abgelehnt.

Der Befehl für all das ist `osyr people`, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py}}:

| Befehl | Wer | Was er tut |
| --- | --- | --- |
| `osyr people list` | alle, auch der Assistent | Namen und wer administriert; sonst nichts |
| `osyr people add NAME [--admin]` | ein Administrator, in einem Terminal | eine neue Person mit verschlüsseltem Home |
| `osyr people remove NAME` | ein Administrator | fragt jedes Mal: das verschlüsselte Home beiseitelegen oder löschen |
| `osyr people admin NAME on\|off` | ein Administrator | macht eine Person zum Administrator oder nicht |
| `osyr people password NAME` | ein Administrator | ein Zurücksetzen für jemanden, der Passwort und Satz verloren hat (die alten Dateien bleiben gesperrt) |
| `osyr people recovery` | die Person | ein neuer Wiederherstellungssatz für sich selbst |

### Zwei Hälften: das Frontend und der root-Helfer {#root-helper}

`osyr people` selbst läuft als die Person, die es getippt hat. Für jede Änderung startet es über `sudo` den root-Helfer {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}}, und `sudo` fragt das **eigene** Passwort des Administrators (es gibt absichtlich keine Regel, die das überspringt). Der Code des Helfers liegt in derselben Datei, `people.py` (`root_main`, `root_add`, `root_remove` ...), sodass der Installer und der Befehl genau dieselben Schritte ausführen.

:::why
Ein mit `sudo` aufgerufener root-Helfer hält den gefährlichen Teil klein und geprüft: Er ist der einzige Code, der `useradd` und `userdel` ausführt, er prüft jeden Namen mit {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}} (Kleinbuchstaben, kein Systemname, nicht mit einem Punkt beginnend), und Geheimnisse erreichen andere Programme nur auf deren Standardeingabe, nie in einer Befehlszeile, wo andere Programme sie sehen könnten. Der Helfer macht sich außerdem „nicht dumpbar“ (`undumpable` in `osyr-people-root`), sodass kein anderes Programm seinen Speicher lesen kann, während ein Passwort darin ist.
:::

Der Assistent kommt an nichts davon heran. `osyr-chat` lehnt jeden Befehl `osyr people` außer `list` ab, bevor er läuft (man suche `words[:1] == ["people"]` in {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat}}), und sagt dem Modell, der Person stattdessen den Befehl zum Tippen zu geben. Die allgemeine Regel steht in [[guards]].

## Zwei Verschlüsselungsschichten {#two-layers}

Eine installierte Festplatte mit Verschlüsselung hat zwei Schlösser, eines im anderen:

1. **Das Volume `/home`** ([[glossary#luks|LUKS2]], von `osyr-install` angelegt). Jeder, der den Computer startet, tippt seine Startpassphrase. Es schützt, was zur Maschine gehört: WLAN-Schlüssel, Bluetooth-Kopplungen, das Systemjournal, die gespeicherten Prompts des Modells (nur auf einem Computer mit einer Person aufbewahrt, benannt nach der Nummer dieser Person: `prefix-u<uid>-...` und, in v0.72.0, `head-u<uid>-...`, siehe `slot_file_ok` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#slot_file_ok}} und [[model-server#saved-prompts]]) und die versiegelten Schlüssel der Personen. Es ist das Schloss des Haushalts, nicht das einer Person.
2. **Das Home jeder Person**, `/home/<Name>`. Es ist ein Ordner, der vom Linux-Kernel selbst verschlüsselt wird (*[[glossary#fscrypt|fscrypt]]*, Richtlinie Version 2: AES-256-XTS für die Inhalte, AES-256-CTS für Dateinamen) mit einem eigenen zufälligen 64-Byte-Schlüssel. Ohne diesen Schlüssel sind die Dateien und sogar ihre Namen unlesbar, für eine andere Person, für einen Administrator, solange die Person abgemeldet ist, oder für jemanden, der die [[glossary#start-up-passphrase|Startpassphrase]] hat und ein anderes System startet.

Dieses Kapitel handelt von der zweiten Schicht. Die erste steht in [[install-and-first-start]].

## Die Schlüsseldatei {#key-file}

Der Schlüssel des Homes wird nie so gespeichert, wie er ist. Er wird in einer **Schlüsseldatei** aufbewahrt, eine pro Person, in `/home/.osyr-state/homekeys/` (Ordner von root, Modus 0700; Dateien 0600). Dieser Ordner liegt auf dem verschlüsselten Volume `/home`, sodass beide System-Slots dieselben [[glossary#key-file|Schlüsseldateien]] sehen ([[boot-and-slots]]).

Eine Schlüsseldatei ist ein kleines JSON-Dokument (`validate_keyfile` in `multiuser.py` prüft seine genaue Form). Sie enthält die uid, den Namen und das Home der Person, eine zufällige Home-Kennung (die auch der Dateiname ist), die Kennung des Schlüssels im Kernel (`key_id`) und eine Liste von **Schlüsselschutzen** (*protectors*). Ein [[glossary#protector|Schlüsselschutz]] ist der Schlüssel des Homes, mit einem Geheimnis versiegelt:

- ein `password`-Schutz, mit dem Anmeldepasswort versiegelt;
- ein `recovery`-Schutz, mit dem [[glossary#recovery-phrase|Wiederherstellungssatz]] der Person versiegelt.

Zum Versiegeln macht der Helfer aus dem Geheimnis mit **argon2id** (einer absichtlich langsamen Funktion, damit das Erraten von Passwörtern offline Zeit und Speicher kostet) einen 32-Byte-Umhüllungsschlüssel und verschlüsselt dann den Schlüssel des Homes mit **ChaCha20-Poly1305**. Die Parameter sind Konstanten in `multiuser.py`: `KDF_T = 2`, `KDF_M_KIB = 327680` (320 MiB Speicher), `KDF_P = 1`, gemessen mit etwa 2 Sekunden pro Versuch auf dem langsamsten Testlaptop. Eine Schlüsseldatei unterhalb der Untergrenzen in `FLOORS` wird als zu schwach abgelehnt (`PARAMS_TOO_WEAK`).

Jede Versiegelung beglaubigt außerdem ein Label, das {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#aad}} aus Version, uid, Name, Home-Kennung, Schlüsselkennung, Art und [[glossary#argon2id|argon2id]]-Parametern bildet. Ein Schutz, der in die Datei einer anderen Person kopiert, in eine andere Art verwandelt oder mit schwächeren Parametern versehen wurde, lässt sich daher nicht öffnen.

:::note
Das Schreiben einer Schlüsseldatei ist atomar (`write_keyfile` in `homekey.py`): eine temporäre Datei, `fsync`, Umbenennen, dann `fsync` des Ordners, alles unter einer Sperre (`flock` auf `homekeys/.lock`). Ein Stromausfall hinterlässt entweder die alte oder die neue Datei, nie je eine halbe.
:::

## osyr-homekey: das einzige Programm, das Schlüssel berührt {#helper}

Alle Schlüsselarbeit erledigt ein root-Programm, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, dessen Code {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}} ist. Seine Befehle stehen in seinem eigenen Kopf: `create`, `open`, `check`, `close`, `lock`, `sweep`, `passwd`, `recover`, `recovery`, `reset` und `status`.

Seine Regeln, vom Anfang von `homekey.py`:

- Es härtet sich zuerst selbst (`harden()`: kein Core-Dump, nicht dumpbar), bevor es ein Geheimnis liest;
- Geheimnisse kommen nur über die Standardeingabe, eines pro Zeile, und ein neuer Wiederherstellungssatz geht nur über den Dateideskriptor 3 hinaus; sie werden in `bytearray`-Puffern gehalten und nach der Benutzung gelöscht;
- der Schlüssel geht durch einen `ioctl`-Aufruf aus genau diesem Prozess an den Kernel (`Kernel.add_key`), sodass ihn kein anderes Programm je sieht;
- die Person, für die es arbeitet, kommt aus der [[glossary#pam|PAM]]-Umgebung (`PAM_USER`) oder, über `sudo`, aus `SUDO_UID`, bei diesen Befehlen nie aus einem Namen in der Befehlszeile;
- es antwortet mit einer JSON-Zeile, `{"ok": ..., "code": ...}`, wie es der Befehl `osyr` tut ([[osyr-cli]]).

Alles, was das System berührt, geht über eine Klasse, `System`, damit die Tests den Kernel und die Programme durch Attrappen ersetzen (`tests/doubles/fscrypt_fake.py`) und alles ohne root ausführen können.

### Ein Home anlegen {#create}

`osyr people add` fragt das neue Passwort zweimal und prüft es (`password_problem` in `people.py`: mindestens 12 Zeichen, nicht der Benutzername, kein häufiges oder Werkspasswort, die Regel in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}). Dann führt `create_account` Folgendes aus:

1. führt `useradd -M` aus (noch kein Home) mit einer nie zuvor vergebenen Benutzernummer (`next_uid`) und den Gruppen `osyr-people` und, für einen Administrator, `wheel`. Das Konto kann sich noch nicht anmelden;
2. ruft `osyr-homekey create` auf, dessen `make_home` den leeren Ordner anlegt, einen zufälligen Schlüssel erzeugt, ihn dem Kernel hinzufügt, die Verschlüsselungsrichtlinie auf den leeren Ordner setzt, die Schlüsseldatei mit beiden Schutzen schreibt, `/etc/skel` ins Home kopiert, **während der Schlüssel geladen ist**, den Schlüssel wieder entfernt und erst dann den Ordner der Person übergibt (kein Prozess dieser uid kommt hinein, solange der Schlüssel geladen ist) und das Passwort mit `chpasswd` setzt (auf dessen Standardeingabe). `osyr people add` ruft es als `osyr-homekey create NAME --must-change` auf (`create_account(..., must_change=True)` in `_add`), die Schlüsseldatei wird also mit `must_change` markiert: Das Passwort ist das des Administrators, nicht das der Person (siehe „Passwörter“ unten). Die erste Person des Installers hat ihr eigenes Passwort getippt, daher lässt der Installer das Flag aus;
3. setzt das Passwort noch einmal über `chpasswd` und löscht mit `chage` jedes Feld der Passwortalterung, weil eine erzwungene Änderung in OSYR immer nur das `must_change` der Schlüsseldatei ist, nie der Ablauf in der Shadow-Datei.

Der Wiederherstellungssatz wird einmal im Terminal gezeigt (14 Gruppen zu je 4 Zeichen, `phrase_of` in `multiuser.py`), und der Administrator muss zwei seiner Gruppen zurücktippen (`confirm_phrase`). Schlägt das fehl, wird alles rückgängig gemacht (`undo_create`): Nie bleibt ein Konto ohne funktionierendes Home und aufgeschriebenen Satz zurück. Bei `add` und bei einem Zurücksetzen sagt `confirm_phrase(..., temporary=True)`, dass der Satz **vorläufig** ist: Der Administrator gibt ihn der Person zusammen mit dem Passwort, und beide öffnen das Home bei der ersten Anmeldung der Person nicht mehr, die einen eigenen Satz erzeugt (siehe „Passwörter“ unten).

## Das Home bei der Anmeldung öffnen {#login-open}

Die Anmeldeprogramme (der grafische Anmeldebildschirm und das Text-`login`) benutzen PAM, die Standard-Linux-Bibliothek, die eine Liste von Prüfungen ausführt, den *Stack*, geschrieben in `/etc/pam.d/greetd` und `/etc/pam.d/login`. OSYR fügt sein eigenes kleines PAM-Modul hinzu, `pam_osyr_home.so`, in C geschrieben in {{file:package/osyr-pam-home/src/pam_osyr_home.c}}. Es enthält keine Kryptografie: Es behält das Passwort nur einen Moment und führt `osyr-homekey` aus.

| PAM-Schritt | Zeile | Was geschieht |
| --- | --- | --- |
| `auth` | `pam_osyr_home.so stash` | nachdem das Passwort akzeptiert wurde, wird eine Kopie im Speicher behalten (`pam_sm_authenticate`) |
| `account` | `pam_osyr_home.so check` | `osyr-homekey check`: Ist die Schlüsseldatei da und gültig? Eine fehlende, beschädigte oder zu schwache Schlüsseldatei lässt die Anmeldung trotzdem durch: Die Sitzung öffnet sich dann gesperrt und sagt das |
| `session` | `pam_osyr_home.so open` | `osyr-homekey open` bekommt das Passwort auf seiner Standardeingabe; die Kopie wird gelöscht |
| Ende der Sitzung | (dieselbe Zeile) | `osyr-homekey close`: War dies die letzte Sitzung der Person, beendet es ihre Programme und entfernt den Schlüssel ([[people-and-homes#sweep]]) |

`cmd_open` in `homekey.py` prüft das Konto erneut (nicht gesperrt oder abgelaufen in `/etc/shadow`), entsiegelt den Schlüssel mit dem Passwort, prüft, dass die Kennung des Schlüssels die in der Schlüsseldatei ist **und** die, die die eigene Richtlinie des Homes nennt (`give_key`), und gibt ihn erst dann dem Kernel. Die ganze Abfolge, Schritt für Schritt, ist die Reise [[when-you-log-in]].

Lässt sich das Home nicht öffnen (eine fehlende Schlüsseldatei, eine Abweichung), gelingt die Anmeldung trotzdem, aber das Modul setzt `OSYR_HOME_LOCKED=1` in die Umgebung der Sitzung. `osyr-session` zeigt dann „your home could not be opened“ (Ihr Home konnte nicht geöffnet werden) und bietet das Abmelden an, und führt nie etwas aus dem gesperrten Home aus ([[login-and-session]]).

:::why
Das Home öffnet sich im Schritt `session`, nicht in `auth`, also nur bei einer Anmeldung, die PAM vollständig akzeptiert hat: Die Kontoprüfungen (`account`) kommen zuerst. In dieser Reihenfolge muss hinterher nichts repariert werden. Und das Modul selbst bleibt klein und frei von Kryptografie; der ganze heikle Code steckt in einem Python-Helfer mit nativen Tests.
:::

### Homes wieder sperren {#sweep}

`close` läuft, wenn eine Sitzung endet, aufgerufen vom PAM-Modul innerhalb des Anmeldeprogramms, das gerade endet, und sperrt das Home
sofort dort, außer die Person hat eine andere Sitzung offen. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.live_sessions}} entscheidet das
anhand der Dateien von logind in `/run/systemd/sessions`. Drei Arten von Sitzungen zählen nicht:

- eine, die logind schon als schließend markiert;
- die Sitzung des eigenen Dienstverwalters der Person (`systemd --user`; die Klassen in `NOT_THE_PERSON`), die nach der letzten
  Abmeldung noch etwa 10 Sekunden „active“ bleibt;
- für `close` genau die Sitzung, die geschlossen wird. Die Datei von logind sagt noch „active“, bis das Anmeldeprogramm endet,
  deshalb erkennt `close` sie an ihrem Leader: dem Prozess, der den Helfer aufgerufen hat.

Jede andere Klasse von Sitzung, auch eine unbekannte, hält das Home offen. Bis v0.74.0 zählten die letzten beiden mit, sodass
`close` das Home offen ließ und erst der Aufräumlauf der nächsten Minute es sperrte.

Als zweite Verteidigungslinie entfernt `osyr-homekey sweep` den Schlüssel jeder Person, die **keine** logind-Sitzung hat. Es läuft
jede Minute ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.timer}}), und `osyr-getty` führt es jedes
Mal aus, wenn der Anmeldebildschirm erscheint.

Bevor ein Schlüssel entfernt wird, werden die übrigen Programme der Person beendet, weil der Kernel einen Schlüssel nicht
vollständig vergessen kann, solange Dateien damit geöffnet sind. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.kill_uid}} tut das in zwei
Schritten (neu in v0.75.0): zuerst SIGTERM, das Signal, das ein Programm bittet, sich zu beenden, dann, nach höchstens 5 Sekunden
(`KILL_GRACE`, ein Limit für den ganzen Lauf, wie viele Personen ein Aufräumlauf auch sperrt), SIGKILL für alles, was übrig ist. Es
geht weiter, sobald alle beendet sind. Meldet sich die Person während dieser Wartezeit erneut an, töten `close` und `sweep` nichts
mehr und lassen das Home offen. Ist der Schlüssel danach noch in Gebrauch, wartet `lock_key` 2 Sekunden und versucht es noch einmal,
diesmal sofort mit SIGKILL; schlägt auch das fehl, ist die Antwort `BUSY`, und der nächste Aufräumlauf versucht es erneut.

:::why
`close` bittet logind nicht, die Sitzungen der Person zu beenden (`loginctl terminate-user`): Der Helfer und das Anmeldeprogramm
laufen innerhalb der Sitzung, die geschlossen wird, und systemd beendete sie mit ihr, bevor der Schlüssel entfernt war. Nur die
Befehle `lock` und `reset`, die von außen ausgeführt werden, bitten zuerst logind, und sie geben ihm höchstens 10 Sekunden (`LOGINCTL_WAIT`).
:::

Bei jedem Start entfernt {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-linger-clear.service}} jede „Linger“-Einstellung einer Person (Linger würde ihre Programme nach dem Abmelden weiterlaufen lassen und damit ihr Home offen).

## Passwörter {#passwords}

Das Passwort einer Person ist nun auch der Schlüssel zu ihren Dateien. Es kann sich also nur über `osyr-homekey` ändern, das Schlüsseldatei und Konto im Gleichschritt hält:

- `passwd` ist OSYRs eigenes kleines Programm ({{file:board/osyr/rootfs-overlay/usr/bin/passwd}}), nicht das übliche setuid-Programm. Es ruft `sudo osyr-homekey passwd` auf; die Regel in {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-homekey}} lässt jede Person genau das ohne Passwort ausführen (und `recovery` und `status`, ebenfalls nur für sich selbst), und der Helfer prüft das alte Passwort selbst.
- Die PAM-Stacks verweigern jeden anderen Weg, das Passwort einer Person zu ändern (`pam_deny.so` für Mitglieder von `osyr-people`).
- `change_password` fügt zuerst den neuen Schutz hinzu, führt dann `chpasswd` aus und lässt dann den alten Schutz fallen. Ein Absturz zwischen zwei Schritten lässt ein Passwort zurück, das das Home noch öffnet; die nächste Anmeldung räumt auf (`heal`).
- Falsche alte Passwörter werden pro Person und pro Befehl gezählt (`tries_allowed`): 5 in 15 Minuten, danach ein Versuch pro Minute (`TRIES_FREE`, `TRIES_WINDOW`, `TRIES_SLOW_EVERY` in `multiuser.py`).

### Die erste Anmeldung, nachdem ein Administrator das Passwort gewählt hat {#must-change}

Wählt ein Administrator das Passwort einer Person, trägt die Schlüsseldatei `must_change`: bei einer mit `osyr people add` hinzugefügten Person und nach einem Zurücksetzen mit `osyr people password` (`cmd_reset` legt das neue Home mit `must_change=True` an). Der Administrator hat dann sowohl das Passwort als auch den Wiederherstellungssatz gesehen, also bekommt die Person bei der nächsten Anmeldung beide als eigene, bevor der Desktop startet (`forced_change_main` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}}; auf einer Textkonsole dieselben Schritte, siehe [[login-and-session]]). `cmd_passwd` in `homekey.py` tut, solange `must_change` gesetzt ist:

1. lehnt dasselbe Passwort noch einmal ab (`SAME_PASSWORD`, mit `hmac.compare_digest` verglichen; nichts ändert sich);
2. erzeugt ein neues Wiederherstellungsgeheimnis (`new_phrase_secret`) und versiegelt es, **bevor** irgendetwas geschrieben wird;
3. ruft `change_password` mit diesem Geheimnis auf: Sein letztes Schreiben der Schlüsseldatei lässt den alten Passwortschutz fallen, setzt den neuen Wiederherstellungsschutz an die Stelle des alten **und** löscht `must_change`, alles in einem atomaren Schreiben. So gibt es nie ein gelöschtes Flag bei weiter geltendem Satz des Administrators;
4. gibt den neuen Satz einmal aus: auf dem Dateideskriptor 3 oder, über `sudo` (das den Deskriptor 3 schließt), als `"phrase"` in seiner JSON-Antwort.

Der Aufrufer zeigt dann den Satz und fragt zwei Gruppen zurück (`own_phrase_step` in `people.py`, mit `show_new_phrase`: bis zu fünf Runden). Vor dem Aufruf des Helfers schreibt der Aufrufer eine Erinnerungsdatei in das eigene Home der Person, `~/.local/state/osyr/phrase-due` (`PHRASE_DUE`, `mark_phrase_due`), und entfernt sie erst, wenn der Satz zurückgetippt wurde (`phrase_done`). Wurde der Satz nie gesehen (ein Stromausfall, Strg+D), findet die nächste Anmeldung die Erinnerung und erzeugt mit `osyr-homekey recovery` einen weiteren (`phrase_due_main` in `login.py`); das beendet die Sitzung nie. Die Erinnerung ist nur eine Erinnerung, keine Sperre: Der Satz des Administrators hat in Schritt 3 schon aufgehört zu funktionieren. Was sich ändert, sind die Schlüsselschutz-Einträge, die den Schlüssel des Homes umhüllen, nicht der Schlüssel selbst (siehe [[people-and-homes#limits]]).

Dieselbe erste Änderung kann auch in `passwd` geschehen (es fragt `osyr-homekey status`, ob `must_change` gesetzt ist, `first_change`; nur die eigene Zeile des Aufrufers zählt, weil der `status` eines Administrators alle auflistet) und in `osyr-firstboot` ([[install-and-first-start]]). Die erste Person des Installers hat ihr eigenes Passwort gewählt, sie wird also nicht erneut gefragt.

## Wiederherstellung {#recovery}

- **Passwort vergessen, Satz zur Hand.** Die letzte Wahl des Anmeldebildschirms, „Forgot your password?“ (Passwort vergessen?), beendet den Bildschirm, und `osyr-getty` führt eine Textkonsole aus (`recover_console` in `login.py`). Sie fragt den Namen, den Satz und ein neues Passwort, und `osyr-homekey recover` (`cmd_recover`) entsiegelt den Schlüssel mit dem Satz und ändert das Passwort wie oben, behält aber `must_change`, wie es war (`clear=False`): Der benutzte Satz kann der sein, den ein Administrator gesehen hat, also kommt die Änderung bei der ersten Anmeldung trotzdem. Sein PAM-Dienst, {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, ist absichtlich eng: Er authentifiziert niemanden und fragt nur, ob das Konto wiederhergestellt werden darf. Siehe [[when-you-forget-your-password]].
- **Ein neuer Satz.** `osyr people recovery` fragt nach dem eigenen Passwort und ersetzt den eigenen Wiederherstellungsschutz (`cmd_recovery`): Der alte Satz funktioniert nicht mehr. Sobald er zurückgetippt ist, entfernt es auch eine `phrase-due`-Erinnerung.
- **Weder Passwort noch Satz.** Ein Administrator führt `osyr people password NAME` aus. `cmd_reset` verschiebt das alte Home **und seine Schlüsseldatei zusammen** nach `/home/.osyr-removed/<Name>-<Datum>-<Uhrzeit>` (noch zu öffnen, falls der Satz auftaucht) und legt ein neues, leeres Home an. Es gibt keine Administratorkopie des Schlüssels von irgendjemandem: Das würde den Sinn zunichtemachen.

`osyr people remove` fragt jedes Mal, ob das Home behalten werden soll: Behaltene Homes gehen in denselben Ordner `/home/.osyr-removed/`, ihre Schlüsseldatei daneben (`_remove_files` in `people.py`).

## Beide System-Slots kennen dieselben Personen {#both-slots}

OSYR hat zwei System-Slots, A und B ([[boot-and-slots]]). Die Konten (`/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/subuid`, `/etc/subgid`) liegen in jedem Slot, aber die Homes und Schlüsseldateien werden geteilt. Würde eine Person auf A hinzugefügt und der Computer später B starten, würde B sie nicht kennen oder ein altes Passwort weiter akzeptieren.

Also wird jede Kontoänderung **aufgeschrieben, bevor sie gemacht wird** (`accounts_changing` in `people.py`, eine Notiz in `/home/.osyr-accounts/pending`) und dann in den anderen Slot getragen (`accounts_carry`). Fällt der Strom dazwischen aus, findet der nächste Start die Notiz: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} führt vor jeder Anmeldung `osyr update image accounts` aus und führt die Konten zusammen (`merge_accounts` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py}}). Die Regeln der Zusammenführung (wer die Administration behält, wenn beide Seiten geändert haben, welches Passwort gewinnt) sind lang und genau; sie stehen in `docs/MULTIUSER-PLAN.md`, Abschnitt 2.3.5, und in [[updates]].

## Was das schützt und was nicht {#limits}

Die Dateien einer Person sind sicher vor jedem, der den Computer in der Hand hat, während diese Person **abgemeldet** ist, mit oder ohne Startpassphrase. Sie sind **nicht** sicher vor einem Administrator, während die Person angemeldet ist (root kann ein offenes Home lesen), noch vor einem Administrator, der das System ändert, um das Passwort bei der nächsten Anmeldung abzufangen. Der Ruhezustand (Suspend) behält die Schlüssel im Speicher. Bis sich eine von einem Administrator hinzugefügte oder zurückgesetzte Person einmal angemeldet hat, öffnen das Passwort und der Satz, die der Administrator gesehen hat, dieses Home noch. Die erste Änderung ersetzt das Passwort und den Satz, die den Schlüssel des Homes entpacken, nicht den Schlüssel selbst: Ein Administrator, der die Schlüsseldatei (oder den entpackten Schlüssel: er kannte das Passwort und ist root) vor dieser ersten Anmeldung kopiert hat, kann das Home danach weiterhin öffnen, ohne das System zu ändern. Ein neuer Schlüssel bei der ersten Änderung ist geplante Arbeit (`docs/MULTIUSER-PLAN.md`, 3.3). Eine Anmeldung über SSH hat keinen Home-Schritt (`/etc/pam.d/sshd` hat kein `pam_osyr_home.so`), sie öffnet also weder das Home noch fragt sie die Änderung bei der ersten Anmeldung. Die vollständige, ehrliche Liste steht in `docs/SECURITY.md`, Schicht 16.

## Wo man als Nächstes schaut

- Der Anmeldebildschirm und die Sitzung: [[login-and-session]].
- Die Prüfungen, die `osyr security status` an Homes ausführt (Richtlinie, Wiederherstellungsschutz, kein Linger): [[security-hardening]].
- Die Tests: `tests/people_cases.py`, `tests/homekey_cases.py`, `tests/pamhome_cases.py`, `tests/multiuser_cases.py` ([[tests-and-bench]]).
