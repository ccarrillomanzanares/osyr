---
id: install-and-first-start
title: Auf die Festplatte installieren und der erste Start
short: Installation & erster Start
summary: osyr-install löscht eine Festplatte und legt die zwei System-Slots und ein verschlüsseltes /home an; osyr-firstboot fragt dann beim ersten Start nach Sprache, Tastatur, Zeitzone, Passwort, Netzwerk und Assistent.
commit: be28ecde
---

## Warum es diesen Baustein gibt {#why}

OSYR wird als ein Image ausgeliefert, das man auf einen USB-Stick schreibt und startet. Zum Ausprobieren genügt das, aber ein Stick ist langsam, geht leicht verloren und hat eine feste Person mit einem Passwort, das alle kennen. Um OSYR täglich zu benutzen, muss es auf der eigenen Festplatte des Computers liegen, mit eigenen Konten und mit verschlüsselten Dateien der Person. Zwei Programme leisten das:

- **`osyr-install`** läuft einmal, vom Stick aus. Es löscht eine Festplatte des Computers und kopiert das System dorthin.
- **`osyr-firstboot`** sind die Fragen beim ersten Start. Es läuft, wenn sich jede Person zum ersten Mal anmeldet.

Der Rest dieses Kapitels folgt ihnen und dann den kleinen Dateien, die dazugehören: der Prüfung des [[glossary#factory-password|Werkspassworts]], den Shell-Dateien jeder Person (`skel`) und ein paar Voreinstellungen in `/etc`.

## Das Werkspasswort {#factory}

Das Image wird mit einem bekannten Passwort ausgeliefert: Das Konto `osyr` und das Konto `root` haben beide das Passwort `osyr` (`FACTORY` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}; es wird in {{file:board/osyr/users.txt}} und in der [[glossary#defconfig|Defconfig]] gesetzt, siehe [[build-and-image]]). Ein bekanntes Passwort ist ein Loch, deshalb kümmern sich drei Stellen darum, ob es noch gilt: die Fragen beim ersten Start, der Installer und `osyr sys status`. Alle benutzen `factorypw.py`, das drei Dinge enthält:

1. **Der Test.** `still_factory()` liest `/etc/shadow` (muss also root sein) und prüft den Hash jedes Kontos in `ACCOUNTS` gegen das Wort `osyr`. Python 3.13 hat kein Modul `crypt`, also ruft `matches()` über `ctypes` die C-Bibliothek `libcrypt` auf, dieselbe, die [[glossary#pam|PAM]] selbst benutzt. Sie antwortet wahr, falsch oder `None`, wenn sie es nicht wissen kann.
2. **Die Regel für ein neues Passwort.** `refusal(password, user)` gibt `None` zurück, wenn das Passwort angenommen wird, oder einen einfachen Satz. `refusal_code()` gibt zusätzlich einen Code (`CODES`: `LENGTH`, `FACTORY`, `NAME`, `KEYBOARD`, `REPEATED`, `COMMON`). Das Minimum sind `MIN_LEN = 12` Zeichen; abgelehnt werden das Werkswort, der eigene Name des Benutzers, Tastaturreihen, ein oder zwei wiederholte Zeichen und eine Liste häufiger Passwörter in den sieben Sprachen. Der Kommentar sagt, dies sei kein Stärkemesser: Es schließt die Türen, die jedem offen stehen. Ein Test prüft, dass `MIN_LEN` gleich `PASSWORD_MIN_LEN` in `multiuser.py` ist, weil das Passwort einer Person auch ihre Dateien sperrt.
3. **Das Flag.** `update_flag()` schreibt `/run/osyr/factory-password` mit den *Namen* der Konten, die noch das Werkspasswort haben (nie ein Geheimnis), und eine zweite leere Datei, `/run/osyr/factory-checked`, die „die Prüfung wurde gemacht“ bedeutet. `warning()` liest das Flag für `osyr sys status`; gewöhnliche Benutzer können die Shadow-Datei nicht lesen, aber das Flag.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check}} ruft `update_flag()` auf. Es wird als root von {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service}} bei jedem Start gestartet und erneut von {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path}}, sobald sich `/etc/shadow` ändert (`PathChanged`: `passwd` und `chpasswd` ersetzen diese Datei, die Warnung verschwindet also, sobald das Passwort geändert ist).

## Der Installer: osyr-install {#install}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-install}} ist ein Python-Programm, das als root vom Stick aus läuft (`sudo osyr-install`). Es **löscht die ganze Festplatte, die man ihm gibt**, deshalb geht der Großteil seines Codes darum, vorsichtig zu sein.

### Was es ablehnt {#refuses}

- Existiert `/etc/osyr/install.conf` schon, ist dies ein installiertes System, und es hält an.
- Hat `root` noch das Werkspasswort (`factory_problem()`), hält es an, weil das System samt dem Konto von root auf die Festplatte kopiert wird. Es sagt der Person, `osyr-firstboot --force` oder `sudo usermod -L root` auszuführen.
- Fehlt ein nötiges Werkzeug (`sfdisk`, `mkfs.vfat`, `mkfs.ext4`, `cryptsetup` ...) oder liegen die [[glossary#grub|GRUB]]-Dateien der Festplatte nicht in `/usr/lib/osyr/boot`.
- Die Quell-Festplatte, eine schreibgeschützte Festplatte oder eine unter 24 GB (`MIN_DISK`) wird von `disks()` als unbrauchbar markiert und lässt sich nicht wählen. `needed_space()` lehnt auch eine Festplatte ab, auf der das System nicht in einen Slot passt oder auf der weniger als 2 GiB für Dateien übrig blieben.
- Nichts wird gelöscht, wenn die Person nicht den Namen der Festplatte erneut eintippt (`--confirm` in Skripten).

### Die Fragen {#questions}

Was vor einer einfachen Frage getippt oder eingefügt wurde, wird verworfen und nicht als Antwort genommen (`yesno.typed`). Der Reihe nach: welche Festplatte; eine Zusammenfassung dessen, was darauf liegt, und des neuen Layouts; der Name der Festplatte zur Bestätigung; **`/home` verschlüsseln?** (standardmäßig ja); wenn ja, die **Startpassphrase** (`passphrase_problem()`: mindestens `MIN_PASSPHRASE = 12` Zeichen, nicht dieselben wenigen Zeichen immer wieder, nichts, das überwiegend aus „osyr“ besteht, kein Benutzername, keine häufigen Passwortwörter, keine Tastaturreihen oder Zählfolgen; die Länge zählt, nicht die Zeichenarten); Benutzername und Passwort der **ersten Person**; und, wenn verschlüsselt, der **Wiederherstellungsschlüssel**. Die Person muss eine zufällig gewählte Gruppe des Schlüssels zurücktippen (`show_recovery_key()`), bevor irgendetwas gelöscht wird. Mit `--passphrase-file` wird der Schlüssel stattdessen in eine neue Datei geschrieben (`--recovery-key-file`, Modus 0600). Die Passphrase gehört dem Haushalt: Sie wird bei jedem Start gefragt, und jede Person hat weiterhin ihr eigenes Passwort.

### Was es aufbaut {#layout}

`partition()` schreibt dieses Layout mit `sfdisk`, mit einer zufälligen Festplattensignatur (damit ein Stick und eine installierte Festplatte nie eine teilen):

| Partition | Größe | Inhalt |
| --- | --- | --- |
| 1 | 256 MiB (`ESP_MIB`) | FAT32 `OSYR_EFI`: das UEFI-GRUB, `grub.cfg` und der Slot-Zustand ([[boot-and-slots]]) |
| 2 | ein Achtel der Festplatte, von 8 bis 16 GiB (`slot_size()`) | Wurzel A, ext4, Label `osyr-a` |
| 3 | dasselbe | Wurzel B, ext4, Label `osyr-b`, leer bis zum ersten Update |
| 4 | der Rest | `/home`, Label `osyr-home` |

### Die Schritte von `install()` {#steps}

1. **Die Festplatte freigeben** (`free_disk()`: aushängen, schließen, Swap aus) und anhalten, wenn noch etwas in Benutzung ist, bevor die Tabelle berührt wird. Von hier an ist `ERASED` wahr, sodass eine Fehlermeldung sagen kann, dass die Festplatte nicht mehr startet.
2. **Partitionieren** und die Dateisysteme anlegen.
3. **`/home` verschlüsseln**, wenn gewünscht: `luks_format()` führt `cryptsetup luksFormat` mit den Optionen aus {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} aus (siehe unten), die Passphrase in Schlüssel-Slot 0 und den [[glossary#recovery-key|Wiederherstellungsschlüssel]] in Slot 1, beide über eine Pipe, nie über eine Befehlszeile oder eine Datei. Das Home-Volume wird dann mit `mkfs.ext4 -O encrypt` angelegt, damit der Ordner jeder Person später einen eigenen Schlüssel bekommen kann ([[people-and-homes]]).
4. **Einbinden** der neuen Wurzel, des laufenden Systems (ein [[glossary#bind-mount|Bind-Mount]] sieht die Wurzel ohne das, was darüber eingebunden ist), der [[glossary#esp|ESP]] und des Home. Dieser Bind-Mount des laufenden Systems wird dann privat gemacht (`mount --make-private`), damit das, was als Nächstes darüber eingebunden wird, nicht auch das laufende System verdeckt.
5. **Verstecken, was die große Kopie nicht mitnehmen darf.** Ordner dieses Mounts werden von leeren `tmpfs` (Dateisystemen im Arbeitsspeicher) verdeckt:
   - was nur zu diesem Start gehört: `/tmp`, `/var/tmp` (dort haben die Dienste ihre privaten temporären Ordner) und das
     Journal (`VOLATILE_PLACES`). Sie kommen als leere Ordner an, `/tmp` und `/var/tmp` wie üblich für alle offen
     (`temp_dirs()`). Sie zu kopieren würde fehlschlagen: Der Ordner eines Dienstes verschwindet, wenn er anhält, und
     journald benennt seine Dateien um und löscht sie;
   - der Zustand, den laufende Dienste neu schreiben (`LIVE_STATE`: WLAN, Bluetooth, Crontabs, Modell-Cache und
     `/var/lib/osyr`), der danach einzeln kopiert wird;
   - bei Verschlüsselung die privaten Orte aus `privstate.PLACES` (WLAN, Bluetooth, Crontabs, Journal, Modell-Cache), die
     auf das verschlüsselte Volume kommen und nie auf die unverschlüsselte Festplatte ([[boot-and-slots#privstate]]).
     `make_private_places()` legt zuerst diejenigen an, die noch kein Dienst erzeugt hat, damit alle versteckt sind; ein
     Link oder eine Datei im Weg bricht die Installation ab.
6. **Das System kopieren** mit `cp -a`, mit Prozentanzeige. Das `/home` des USB-Sticks wird nicht kopiert. Danach werden
   die Masken entfernt, und `copy_live()` kopiert die Zustandsordner einzeln; bei Verschlüsselung legt
   `privstate.fill()` die privaten in `/home/.osyr-state` ab. So werden die WLAN-Netze des USB-Sticks übernommen. In
   beiden Fällen wird ein Ordner, in dem während des Kopierens eine Datei verschwunden ist oder ersetzt wurde, erneut
   kopiert, mit insgesamt höchstens `VANISH_TRIES` Versuchen (3, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}).
   Die gespeicherten Prompts des Modells werden nicht kopiert: Ihr Ordner kommt leer an. Jeder andere Kopierfehler bricht
   die Installation ab.
7. **Die erste Person anlegen** im neuen System (`first_person()`, mit `chroot`): Es entfernt das Konto `osyr` des USB-Sticks, legt den Zustandsordner an und ruft `people.create_account()` mit `admin=True` auf. Das erzeugt das Konto, das verschlüsselte Home und den [[glossary#recovery-phrase|Wiederherstellungssatz]]. Die Person hat dieses Passwort selbst getippt, also bleibt `must_change` der Schlüsseldatei aus (anders als bei `osyr people add`). Die Person ist Administrator ([[people-and-homes]]).
   Dann **die Antworten des ersten Starts vom Stick mitnehmen** (`carry_first_start()`, siehe [[install-and-first-start#carry|unten]]), wenn der erste Start des Sticks abgeschlossen war.
8. **Die Wurzel konfigurieren** (`configure_root()`): `/etc/crypttab`, eine Zeile in `/etc/fstab` und `/etc/osyr/install.conf` (siehe unten).
9. **GRUB installieren** (`install_grub()`): die ersten 440 Bytes von `boot.img` in den ersten Sektor (die Partitionstabelle bleibt unberührt), der BIOS-Kern in die Lücke vor Partition 1, `BOOTX64.EFI` auf die ESP, und die `grub.cfg` und `grubenv`, die `slots.grub_cfg()` und `slots.grubenv("a")` erzeugen ([[boot-and-slots]]).
10. **Synchronisieren und aufräumen.** Alles Eingebundene wird in `finally` wieder ausgehängt. Während des Kopierens ist die Bildschirmsperre angehalten (`/run/osyr/no-idle`), weil der Bildschirm am Ende eines langen Kopiervorgangs einmal schwarz wurde.

Danach sieht die Person den Wiederherstellungssatz und tippt zwei Gruppen zurück (`check_phrase()`, bis zu fünf Runden). Mit `--user-phrase-file` wird der Satz stattdessen in eine neue Datei geschrieben.

Die Dateien, die es in die neue Wurzel schreibt:

| Datei | Inhalt |
| --- | --- |
| `/etc/crypttab` | `home UUID=... none luks,tries=0`: systemd fragt beim Start auf der Konsole nach der Passphrase und bei einem Tippfehler erneut (root ist gesperrt, der Notfallmodus würde also nicht helfen). Es gibt kein `discard`, das jedem mit der Festplatte verraten würde, welche Blöcke leer sind. |
| `/etc/fstab` | `/dev/mapper/home` (oder die einfache UUID) auf `/home`, ext4, `defaults,nosuid,nodev` |
| `/etc/osyr/install.conf` | `DATE`, `DISK_ID` (die Signatur), `SLOT=a`, `MODEL`, `ENCRYPTED=yes\|no`, `ADMINS=<Name>`. Modus 0644: Namen und eine Kennung, kein Geheimnis. Viele Programme lesen sie, um zu wissen: „das ist eine installierte Festplatte“. |

Auf einer Festplatte meldet sich niemand automatisch an: Der Anmeldebildschirm fragt ([[login-and-session]]).

### Die Antworten des Sticks gehen mit der ersten Person: carry.py {#carry}

Der persönliche Ordner des Sticks wird nicht kopiert, aber was sein erster Start gefragt hat, soll nicht zweimal gefragt
werden. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/carry.py}} hält eine ausdrückliche Liste, und nur diese
Liste wird mitgenommen:

| Antwort | Datei im persönlichen Ordner |
| --- | --- |
| Sprache | `~/.config/osyr/lang` |
| Tastatur | `~/.config/sway/config.d/10-osyr-keyboard.conf` |
| Aussehen | `~/.config/osyr/theme.conf` (und die daraus erzeugte sway-Datei), und `~/.config/osyr/welcome.conf`, der Startbildschirm des Chats ([[desktop#welcome]]) |
| Assistent | `~/.config/osyr/ai.json`: die Anbieter, **mit ihren API-Schlüsseln**, der aktive und der zweite, die Temperatur |

Die Antworten der Maschine (ihre Sprache, Zeitzone, Konsolentastatur, WLAN) sind schon in der Kopie des Systems. Nichts
anderes aus dem Ordner des Sticks geht mit: keine Chats, Notizen, E-Mails oder Browserdaten.

Das Installationsprogramm behandelt den Ordner des Sticks als Daten, die sein Konto geformt haben könnte.
`carry.read_file()` öffnet jede Datei vom Ordner abwärts, einen Namen nach dem anderen, ohne einem Link zu folgen, und
nimmt nur eine reguläre Datei unter einer Größengrenze an; danach wird jede Datei gelesen und geprüft (eine Sprache und
eine Tastatur aus den eigenen Listen des ersten Starts, die eigenen Namen des Aussehens, `ai.json` Feld für Feld, mit
`http(s)`-Adressen und Schlüsseln ohne Steuerzeichen). Geschrieben wird aus den Werten, die die Prüfung bestanden haben,
nie aus den gelesenen Bytes; jeder Fehler in `ai.json` lässt die ganze Datei zurück.

Alles, was `osyr ai` geschrieben haben könnte, geht durch, alles, was es nicht geschrieben haben kann, wird abgelehnt; ein
harter Link wird ebenfalls abgelehnt. Kein Fehler dort kann die Installation anhalten, nicht einmal eine Datei, die für
den JSON-Parser zu tief verschachtelt ist.

Ein Anbieter, an den die Unterhaltungen gesendet würden (der aktive oder der zweite), oder einer, der als unsicher
markiert ist, wird auf der Festplatte nicht ohne das Ja der Person benutzt. Bevor etwas gelöscht wird, zeigt das
Installationsprogramm jeden mit dem Satz, den `osyr ai use` zeigt („Your conversations will be sent to ...“, und „ohne
das Zertifikat des Servers zu prüfen“ bei einem unsicheren) und fragt einmal; Enter heißt Ja. Mit einem Nein oder bei
einer Installation per Skript (`--user`) werden die Anbieter mitgenommen, aber die Festplatte startet mit dem lokalen
Modell: `active` ist `local`, `second` ist `off`, und kein `insecure`-Flag geht mit. Die Zeile, die sagt, was
mitgenommen wurde, nennt den benutzten Anbieter und seinen Server.

Zum Schreiben muss der neue Ordner offen sein: Er ist mit dem eigenen Schlüssel der Person verschlüsselt
([[people-and-homes]]). Das Installationsprogramm prüft, dass der Ordner seine Verschlüsselungsrichtlinie hat, ruft
`osyr-homekey open` mit dem Passwort der Person auf der Standardeingabe auf (wie das PAM-Modul der Anmeldung), schreibt
jede Datei mit 0600 (neue Ordner 0700) im Besitz der Person über eine temporäre Datei, die an ihren Platz umbenannt
wird, und nimmt den Schlüssel danach selbst über den Kernel wieder weg, egal was rund um `open` passiert (eine
Zeitüberschreitung, Strg+C, ein Fehler). Es benutzt nie `close` oder `lock` des Helfers: Sie beenden jeden Prozess der
uid der Person. Drei Dinge halten die Sitzung des Sticks selbst aus dem neuen Ordner heraus, solange sein Schlüssel
geladen ist: Jede Einhängung des Ziels liegt unter dem Ordner des Installationsprogramms `/run/osyr-install`, der root
gehört und 0700 ist, egal welche umask gilt (ein dort zurückgebliebener Ordner, der nicht root gehört, hält die
Installation an, bevor die Festplatte berührt wird); die erste Person bekommt nie die uid des Kontos des Sticks
(`first_person()` vermerkt sie als vergeben, bevor es das Konto entfernt, also bekommt sie die nächste); und
`osyr-homekey create` übergibt den Ordner der Person erst, wenn ihr Schlüssel wieder weg ist. Scheitert am Ende ein
Aushängen oder das Entfernen des Schlüssels, sagt das Installationsprogramm es und bittet, den Computer auszuschalten,
bevor man ihn verlässt.

Wenn der erste Start des Sticks abgeschlossen war, schreibt das Installationsprogramm auch die Markierung der Maschine
`/var/lib/osyr/machine-setup-done`, und das `firstboot-done` der Person, wenn alles Beantwortete mitgenommen wurde. Es
sagt in einer Zeile, was es mitgenommen hat. Konnte etwas nicht mitgenommen werden, sagt es was und warum, die
Installation geht weiter, und der erste Start auf der Festplatte fragt noch einmal. War der erste Start des Sticks nie
abgeschlossen, wird nichts mitgenommen.

### Die Verschlüsselungsparameter: diskcrypt.py {#diskcrypt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} hat 33 Zeilen und enthält nur die Parameter, damit kein Standardwert eines neueren `cryptsetup` sie unbemerkt ändern kann: LUKS2, die Chiffre `aes-xts-plain64` mit einem 512-Bit-Schlüssel (XTS teilt ihn, also AES-256 für die Daten) und die Schlüsselableitung `argon2id`. Ihren Speicher- und Zeitbedarf überlässt es `cryptsetup` (`PBKDF_MEMORY_KIB = None`), das den Computer misst und den Speicher durch den RAM begrenzt, sodass auch ein 4-GB-Computer von 2014 die Festplatte noch öffnen kann, in etwa 2 Sekunden. `format_options()` und `pbkdf_options()` liefern die Befehlszeilenoptionen; `osyr-install` und `osyr security status` benutzen beide.

:::note
Die Wurzelpartitionen sind nicht verschlüsselt: OSYR startet ohne initramfs, also muss der Kernel die Wurzel selbst lesen ([[boot-and-slots]]). Nur `/home` ist verschlüsselt, und der persönliche Zustand des Systems wird dorthin verlegt.
:::

## Der erste Start: osyr-firstboot {#firstboot}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-firstboot}} wird von `osyr-console` gestartet, dem Fenster auf dem ersten Arbeitsbereich, vor dem Assistenten ([[desktop]]). Es tut nichts, wenn die Flag-Datei der Person `~/.local/state/osyr/firstboot-done` existiert, außer es läuft mit `--force`. Es schreibt diese Datei, wenn es gut endet; das Installationsprogramm schreibt sie auch, für die erste Person, wenn es alle Antworten des ersten Starts vom Stick mitgenommen hat ([[install-and-first-start#carry|oben]]), sodass diese Person nichts noch einmal gefragt wird.

Jede Frage wird nur von Tasten beantwortet, die nach ihr gedrückt werden (`ask` im Programm, über `yesno.typed`;
v0.76.0). Das „Press Enter“ des ersten Hinweises wird erneut gefragt, solange weiter Tasten ankommen, und eine
„[Y/n]“-Frage zählt dann als Nein.

Es arbeitet in einem von zwei **Modi**, aus `mode()`:

- **stick** (USB-Stick): keine `install.conf`, oder ein Konto, das nicht in `osyr-people` ist. Ein Durchlauf mit den alten Schritten.
- **person**: eine installierte Festplatte. Es gibt *persönliche* Schritte für jede Person und *Maschinen*-Schritte nur für einen Administrator, wenn die Maschine noch nicht eingerichtet ist (das Flag `/var/lib/osyr/machine-setup-done`, das root gehört).

| Modus | Schritte, der Reihe nach |
| --- | --- |
| stick | Sprache, Tastatur, Zeitzone, Passwort, Netzwerk, Assistent |
| person | Passwort (nur wenn ein Administrator es für sie gewählt hat), Sprache (ihre eigene), Tastatur, Aussehen, ihr eigener Assistent; dann, für einen Administrator auf einer noch nicht eingerichteten Maschine: Sprache (die der Maschine), Zeitzone, Netzwerk, Assistent |

Jeder Schritt ist eine Funktion. Was sie tun:

- **Bevor es losgeht:** ein Hinweis, dass OSYR in Entwicklung ist, Fehler machen kann und man ihm keine sensiblen Daten geben sollte. Der Chat zeigt ihn nur noch einmal und nur einer Person ohne Spur dieses Schritts (keine Markierung `firstboot-done`, etwa ein Chat, der geöffnet wurde, bevor der erste Start lief), und merkt es sich dann (`welcome.disclaimer_due()`, [[desktop#welcome]]).
- **Sprache** (stick, Maschine): schreibt `/etc/locale.conf` über `sudo`. Die eigene Sprache einer Person geht nach `~/.config/osyr/lang` (`LANG=xx_YY`), von `osyr-session` gelesen. Die sieben Sprachen stehen in `LANGUAGES`.
- **Tastatur:** schreibt `~/.config/sway/config.d/10-osyr-keyboard.conf` und teilt es sway mit; auf dem Stick schreibt es auch `/etc/vconsole.conf`.
- **Zeitzone:** eine von zwölf Zonen oder ein getippter Name; es verlinkt `/etc/localtime` mit `sudo`.
- **Passwort** (`set_password`, stick): Es **lässt sich nicht überspringen**. Es fragt nach einem neuen Passwort, das `factorypw.refusal()` besteht, setzt es mit `chpasswd` (über `sudo -S`, das Passwort auf der Standardeingabe) und **sperrt dann root** (`usermod -L root`). Endet es ohne das, wird das Flag nicht geschrieben, und die Frage kommt beim nächsten Start wieder. Strg+D verlässt; Strg+C fragt erneut.
- **Passwort** (`personal_password`, person): nur wenn ein Administrator das erste Passwort dieser Person gewählt hat (`must_change_pending()` über `osyr-homekey status`). Es führt `osyr-homekey passwd` mit dem alten und dem neuen Passwort auf der Standardeingabe aus, weil das Passwort auch die Dateien der Person sperrt und sein Schlüssel neu umhüllt werden muss ([[people-and-homes]]). Nie `chpasswd`. Dasselbe Passwort noch einmal wird abgelehnt (`SAME_PASSWORD`). Der Helfer ersetzt auch den Wiederherstellungssatz, den der Administrator gesehen hat, und der Schritt zeigt den neuen eigenen der Person und fragt zwei Gruppen zurück (`people.own_phrase_step`; siehe [[people-and-homes#must-change]]). Ist keine Passwortänderung fällig, aber noch ein Satz geschuldet (die Erinnerung `phrase-due` einer abgebrochenen ersten Anmeldung), fragt `owed_phrase_step` nach dem Passwort und erzeugt einen neuen Satz; bleibt er leer, kommt er später wieder und blockiert nie den ersten Start. Er wird pro Anmeldung nur einmal gefragt: `osyr-session` fragt ihn vor dem Desktop und exportiert `OSYR_MUST_CHANGE=done`, was dieser Schritt erbt; ein dort übersprungener Satz wartet also bis zur nächsten Anmeldung.
- **Netzwerk:** zeigt die WLAN-Netze (`osyr net wifi scan`), fragt nach einem und verbindet. Das Passwort geht mit `--password-stdin`.
- **Aussehen:** dunkel, hell oder klassisch, mit `osyr ui theme`.
- **Assistent:** `osyr ai advise --measure` misst, wie schnell das lokale Modell läuft, und zeigt, wo es laufen sollte ([[model-server]]). Nichts ändert sich, wenn die Person es nicht verlangt (`osyr ai pair`). Der Assistentenschritt einer Person bietet nur an, ein eigenes Modell zu verbinden; sein Schlüssel bleibt in ihrem Home.

Geheimnisse gehen nie in eine Befehlszeile. Das Programm schreibt am Ende auch eine Zeile in die Spur (`trace.timed("firstboot")`), die „finished“ (beendet) sagt oder welche Schritte fehlschlugen, nie, was getippt wurde ([[diagnostics]]). Ein Schritt, der fehlschlägt, wiederholt nicht den ganzen ersten Start: Er gibt aus, wie man ihn erneut ausführt, und nur die zwei Passwortschritte kommen tatsächlich wieder.

## Die Shell-Dateien: skel {#skel}

Das Home jeder Person beginnt mit zwei Dateien, `.bashrc` und `.bash_profile`, aus einer Quelle: {{dir:board/osyr/rootfs-overlay/usr/share/osyr/skel/}}. `post-build.sh` installiert sie nach `/etc/skel`, das `osyr-homekey create` in jedes neue verschlüsselte Home kopiert, und nach `/home/osyr` für den Stick ([[build-and-image#postbuild]]).

- `.bash_profile` liest `.bashrc`, und wenn keine grafische Sitzung läuft und das Terminal `/dev/tty1` ist, führt es `exec /usr/bin/osyr-session` aus. So wird eine Anmeldung auf der ersten Konsole zu einem Desktop ([[when-you-log-in]]).
- `.bashrc` setzt einen farbigen Prompt und zwei Aliase, `ls` mit Farben und `chat` für `osyr-chat`, nur in interaktiven Shells, und lädt die Tab-Vervollständigung des Befehls `osyr` ([[osyr-cli#completion]]) sowie Strg+Z / Strg+Y, um das am Prompt Getippte rückgängig zu machen und wiederherzustellen ([[desktop]]).

Dateien in einem Home gehören der Person, und root darf dort nie schreiben: Ein in ein Home eingeschmuggelter Link könnte root dazu bringen, etwas anderes zu ändern. Updates können diese Dateien also nicht direkt ändern. Stattdessen läuft {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync}} **als die Person**, von `osyr-session` bei jeder Anmeldung aufgerufen, und ruft `sync()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py}} auf. Es folgt derselben Drei-Wege-Regel wie der Code-Updater, mit drei Kopien jeder Datei: der jetzt ausgelieferten (*new*), der beim letzten Mal ausgelieferten, kopierten (*base*, in `~/.local/state/osyr/skel-base` aufbewahrt) und der Datei der Person (*current*):

| Fall | Ergebnis |
| --- | --- |
| die Datei der Person ist gleich der neuen | `current`: nichts zu tun |
| die Datei der Person ist gleich der Basis (nie geändert) | `installed`: die neue wird geschrieben |
| nur die Person hat sie geändert | `kept` |
| beide haben geändert, oder die Basis ist unbekannt | `conflict`: die der Person bleibt, und die neue wird als `<Datei>.osyr-new` gespeichert |
| die Person hat sie gelöscht | `kept`: nicht zurückgebracht, solange sich die ausgelieferte Datei seither nicht geändert hat; hat sie sich geändert, wird die neue geschrieben (`installed`) |
| die Datei ist ein Link oder etwas, das keine Datei ist | `skipped` (ein Link ist die eigene Einrichtung der Person, zum Beispiel ein Dotfiles-Werkzeug) |

`osyr-skel-sync` baut außerdem den Schriftcache der Person einmal pro Image neu auf (`osyr/fontcache.py`) und hindert den Start der Sitzung nie.

Der Ordner {{dir:board/osyr/rootfs-overlay/home/osyr/}} enthält **eingefrorene** Kopien derselben zwei Dateien. Sie dürfen nie bearbeitet oder entfernt werden: Ein System, dessen Updater älter ist als `skel/`, würde sie im neuen Baum verschwunden sehen und aus dem Home der Person löschen, und `.bash_profile` ist es, was die Sitzung startet. `FROZEN` in `skel.py` hat ihre Hashes, sodass eine Datei, die noch eine von ihnen ist, als unberührt gilt.

## Voreinstellungen in /etc {#etc}

Drei kleine Dateien, mit denen der Installer und der erste Start arbeiten:

- {{file:board/osyr/rootfs-overlay/etc/locale.conf}}: `LANG=es_ES.UTF-8`, das System startet also auf Spanisch, bis eine Person oder ein Administrator eine andere Sprache wählt.
- {{file:board/osyr/rootfs-overlay/etc/vconsole.conf}}: `KEYMAP=es`, die spanische Tastatur auf den Textkonsolen. Auf dem Stick schreibt der erste Start sie neu; auf einer installierten Festplatte geht die Tastaturwahl der Person nur an sway.
- {{file:board/osyr/rootfs-overlay/etc/login.defs}}: was die Shadow-Werkzeuge (`useradd` und andere) lesen. Hier: `HOME_MODE 0700` (ein neues Home ist für andere geschlossen), Benutzer- und Gruppennummern von 1000 bis 59999 (derselbe Bereich wie `FIRST_UID` und `LAST_UID` in `multiuser.py`), `SHA512`-Passwort-Hashes und die Bereiche für die Nummern, die Rootless-Container benutzen (`SUB_UID_*`, `SUB_GID_*`, siehe [[the-box]]).

## Was das nicht tut {#limits}

- Es installiert nicht neben einem anderen System auf einer Festplatte: Die ganze gewählte Festplatte wird gelöscht.
- Nur `/home` ist verschlüsselt. Die Wurzel des installierten Systems ist eine Kopie des öffentlichen Images.
- Die Startpassphrase gehört dem Haushalt: Wer sie kennt, kann den Computer starten, aber nicht das Home einer Person öffnen, wofür das eigene Passwort dieser Person nötig ist.
- Eine vergessene Passphrase kann nur durch den Wiederherstellungsschlüssel ersetzt werden, den OSYR nicht aufbewahrt.
