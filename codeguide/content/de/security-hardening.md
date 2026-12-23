---
id: security-hardening
title: Härtung und osyr security status
short: Härtung & Status
summary: Die eigenen Schutzmaßnahmen des Systems (Firewall, Kernel-Einstellungen, sudo-Regeln, setuid-Programme, private Ordner) und die nur lesende Prüfung, die sagt, welche davon gelten.
commit: 9db4fdde
---

## Warum es diesen Baustein gibt {#why}

Ein Computer mit einem lokalen Assistenten, der Befehle ausführt, mehreren Personen, die ihn teilen, und einem Netz im Café: Jedes davon
ist eine Möglichkeit, dass etwas schiefgeht. Dieses Kapitel handelt von den Schutzmaßnahmen des **Systems selbst**, denen, die
da sind, wer auch immer den Computer benutzt, und von dem Befehl, der sie prüft.

Zwei Aufgaben, mit Absicht getrennt:

1. **Die Schutzmaßnahmen setzen.** Einfache Konfigurationsdateien im Image: eine Firewall, Kernel-Einstellungen, Regeln für `sudo`, eine
   geschlossene Liste von Programmen, die mit zusätzlichen Rechten laufen dürfen, Zugriffsregeln für Mikrofon und Kamera.
2. **Sagen, welche davon gelten.** `osyr security status` liest den laufenden Computer und meldet eine Punktzahl und was durchfällt. Es
   ändert nichts, fragt nichts und sendet nichts weg.

Was den Assistenten schützt (was er ausführen darf, wann er fragt), ist ein anderes Kapitel: [[guards]]. Was die Dateien einer
Person schützt, ist [[people-and-homes]]. Dieses Kapitel ist der Boden unter beiden.

## Die Firewall {#firewall}

{{file:board/osyr/rootfs-overlay/etc/nftables.conf}} ist der Regelsatz von **nftables**, dem Paketfilter von Linux. Er wird
von {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firewall.service}} geladen, die vor dem Netzwerk startet
(`Before=network-pre.target`, keine Standardabhängigkeiten), sodass es nie einen Moment gibt, in dem alles offen ist. Die Einheit ist
in der Preset-Liste des Images aktiviert.

Die Regeln in einfachen Worten:

- Alles darf **hinaus** (`chain output`, Policy accept).
- Beim **Hereinkommen** ist die Policy **drop** (`chain input`). Hereingelassen werden: der eigene Loopback des Computers, Antworten auf Verbindungen,
  die von hier geöffnet wurden (`ct state established,related`), ein paar Arten von ICMP (die Fehlertypen und Ping langsam:
  5 pro Sekunde), die Nachbarerkennung von IPv6, Router-Ankündigungen und Multicast-Listener-Anfragen (IPv6 funktioniert ohne sie
  nicht), die Antworten des DHCP-Servers und die Antworten von Druckern und Scannern auf mDNS. Pakete mit ungültigem
  Verbindungszustand werden verworfen.
- Das **Weiterleiten** zwischen Netzen wird verworfen (`chain forward`).
- Eine weitere Tür, **`share4`**: eine Menge von Paaren (Heim-Subnetz, Port) mit einem Timeout. `osyr share` öffnet einen Port zum
  Heimnetz, solange es läuft, über ein kleines root-Programm, und der Kernel schließt ihn von selbst, wenn die Zeit um ist
  ([[sync-and-sharing]]).

Die Tabelle heißt `inet osyr`; die Datei beginnt mit `destroy table inet osyr` und legt sie neu an, sodass ein Neuladen nie
die Regeln anderer Programme berührt (Container, ein VPN). Um lokal etwas zu öffnen, legt eine Person eine `*.nft`-Datei in
`/etc/nftables.d/` ab (siehe {{file:board/osyr/rootfs-overlay/etc/nftables.d/README}}) und führt
`sudo systemctl reload osyr-firewall` aus. Die Einheit nutzt nur wenige Sandbox-Optionen (`NoNewPrivileges` und ähnliche) und
sagt, warum: Ein Fehler in dieser Einheit ist ein Computer ohne Firewall.

:::note
Anrufe brauchen hier nichts Geöffnetes: Der Telefonanbieter sendet eingehende Anrufe über die Verbindung, die OSYR zuerst geöffnet hat, und
das ist eine Antwort, die die Firewall hereinlässt ([[calls]]).
:::

## Kernel- und Netzwerk-Einstellungen {#sysctl}

{{file:board/osyr/rootfs-overlay/etc/sysctl.d/80-osyr-hardening.conf}} wird beim Start von `systemd-sysctl` gelesen. Jede Zeile
hat einen Kommentar, der sagt, was sie kostet und was sie verhindert. Die Gruppen:

| Gruppe | Beispiele | Was sie verhindert |
| --- | --- | --- |
| was der Kernel Programmen sagt | `kernel.kptr_restrict`, `dmesg_restrict`, `perf_event_paranoid` | dass ein Programm der Person Kernel-Adressen oder Logs erfährt |
| Programm gegen Programm | `kernel.yama.ptrace_scope = 1`, `fs.suid_dumpable = 0`, `fs.protected_*` | das Lesen des Speichers eines anderen Programms, Speicherabzüge privilegierter Programme, Tricks mit Links und Dateien in `/tmp` |
| Code in den Kernel laden | `unprivileged_bpf_disabled`, `kexec_load_disabled`, `sysrq = 0` | dass ein Programm eigenen Code in den Kernel lädt, ein anderer Kernel, die SysRq-Taste |
| Netzwerk | `accept_redirects = 0`, `send_redirects = 0`, `use_tempaddr = 2`, `ping_group_range` | dass ein Router die Pakete dieses Computers umlenkt; eine stabile IPv6-Adresse, die der Person folgt; und es lässt `ping` ohne setuid-Programm funktionieren |

Jeder Schlüssel existiert im Kernel des Images (ein Test liest die `.config` des Kernels), sodass keiner ein `-` davor hat: Ein fehlender Schlüssel
muss beim Start auffallen, nicht ignoriert werden. Benutzer-Namensräume sind mit Absicht **nicht** abgeschaltet: Die Box ([[the-box]]) braucht sie.

## Administratorrechte: sudo {#sudo}

Bei OSYR ist eine Person, die Administrator ist, Mitglied der Gruppe `wheel`. Die Dateien in
{{dir:board/osyr/rootfs-overlay/etc/sudoers.d/}} bestimmen, was `sudo` ihr erlaubt:

- `00-osyr-defaults`: die eigenen Einstellungen von `sudo`, ausgeschrieben, damit sie nicht vom Paket abhängen. Ein fester `secure_path`,
  `env_reset`, `use_pty`, und ein gemerktes Passwort nur für ein Terminal und höchstens 5 Minuten (`timestamp_type=tty`,
  `timestamp_timeout=5`).
- `wheel`: `%wheel ALL=(ALL:ALL) ALL`. Ein Administrator darf alles, **mit seinem Passwort**.
- `zz-osyr-*`: einige genaue Befehle, die **kein Passwort** brauchen, nach Gruppe und nie nach Personennamen. Sie sortieren mit Absicht nach
  `wheel`, weil `sudo` die letzte passende Regel anwendet und die von `wheel` sonst über sie siegen würde.

| Datei | Wer | Der Befehl, sonst nichts |
| --- | --- | --- |
| `zz-osyr-cron` | alle (`%osyr-people`) | `osyr-crontab`, die eigene crontab der Person |
| `zz-osyr-disk` | alle | `osyr-automount eject *`, ein für sie eingehängter Datenträger |
| `zz-osyr-firewall` | alle | `nft list ruleset`, das nur liest |
| `zz-osyr-power` | alle | `systemctl suspend`, wenn der Akku leer wird |
| `zz-osyr-share` | alle | `osyr-share-port open *` und `close *` |
| `zz-osyr-homekey` | alle | `osyr-homekey passwd`, `recovery`, `status`: das eigene Passwort und der eigene Satz der Person ([[people-and-homes]]) |
| `zz-osyr-firefox` | alle | `systemctl start --no-block osyr-firefox-update@person.service`: installiert oder aktualisiert den anderen Browser, als sein eigenes Konto ([[the-box#other-browser]]) |
| `zz-osyr-settings` | alle und `wheel` | `osyr-settings-root` mit einem festen ersten Wort (unten) |

{{file:board/osyr/rootfs-overlay/etc/pam.d/sudo}} ist OSYRs eigene Kopie der [[glossary#pam|PAM]]-Datei von sudo, ohne die Option, die ein
leeres Passwort akzeptiert, und ohne Home-Schlüssel-Zeile: Ein an `sudo` getipptes Passwort darf nie das Home von irgendjemandem öffnen. Ihre
Zeile `pam_wheel.so use_uid` bedeutet, dass nur ein Mitglied von `wheel` (oder root) die Passwortprüfung von `sudo` bestehen kann; die
passwortlosen Regeln oben überspringen diese Prüfung.

### Der root-Helfer für Einstellungen {#settings-root}

`osyr-settings-root` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-settings-root}}) ist ein kleines Programm, das
Personen über `sudo` ohne Passwort als root ausführen dürfen, und nur mit diesen Argumenten:

| Wort | Wer | Was |
| --- | --- | --- |
| `timezone AREA/CITY` | eine Person oder ein Administrator | lässt `/etc/localtime` auf eine Zone der tzdata des Images zeigen |
| `lid suspend\|lock\|ignore` | eine Person oder ein Administrator | was das Zuklappen des Deckels bei Netzbetrieb bewirkt (im Akkubetrieb geht es immer in den Ruhezustand) |
| `power battery\|auto` | eine Person oder ein Administrator | das Energieprofil jetzt |
| `bt-reset` | eine Person oder ein Administrator | holt einen Bluetooth-Adapter zurück, der nach dem Ruhezustand verschwunden ist (`osyr bt reset`, [[everyday-tools#net-bt]]): Es führt `osyr-bt-recover reset` aus und gibt dessen einzige JSON-Zeile weiter; kein Wort des Aufrufers erreicht dieses Programm |
| `login-look THEME ACCENT LANG KEYBOARD` | nur der Aufruf eines Administrators; sonst tut es nichts und sagt das | die Kopie des Aussehens für den Anmeldebildschirm |
| `llama-threads N\|default` | ein Administrator | Threads für das lokale Modell |
| `power-limit WATTS\|default` | ein Administrator | die Dauerleistungsgrenze des Prozessors am Netz: 1 bis 3 ASCII-Ziffern oder `default`; es führt `osyr sys power limit-apply --set` aus, das die Grenzen prüft, speichert und anwendet ([[diagnostics#power-limit]]) |
| `background pause\|resume` | ein Administrator | die tägliche Update-Prüfung höchstens 24 Stunden pausiert |

Die sudoers-Regel ist **nie die einzige Sperre**. Der Helfer prüft den Aufrufer erneut über `SUDO_UID` und die Kontodateien
(`caller`; ein als Argument angegebener Name wird nie geglaubt), prüft jedes Wort (eine Zone muss eine echte kompilierte Datei im
tzdata-Ordner sein, nie ein Link hinaus) und gibt eine Zeile JSON aus. Das ist der Grund, warum eine Person die Zeitzone ändern kann,
ohne Administrator zu sein, und eine Person weder die Threads des Modells noch die Leistungsgrenze des Prozessors ändern kann.

Die Prüfung `admin.passwordless_rules` ([[security-hardening#status]] weiter unten) hält dieselben Regeln, Wort für
Wort, in `PEOPLE_RULES` und `WHEEL_RULES` von `secchecks.py`: Eine Regel, die zu `zz-osyr-settings` hinzukommt, muss
auch dort hinzukommen, sonst schlägt die Prüfung fehl. v0.73.0 hat `bt-reset` zur ersten Liste und `power-limit` zur
zweiten hinzugefügt.

### Wie oft der Assistent fragt {#sudo-password}

{{file:board/osyr/rootfs-overlay/etc/osyr/security.conf}} hat eine Zeile, `SUDO_PASSWORD`: `always`, `task` oder `minutes`
(der Standard: einmal, dann 5 Minuten nicht wieder). Sie bestimmt, wie oft die Administratorbefehle des *Assistenten* nach dem
Passwort fragen. Sie wird mit `osyr sys sudo` geändert, das zuerst nach dem Passwort fragt, sodass der Assistent seine eigene
Grenze nicht schwächen kann ([[guards]]).

Die Einstellung gilt für die Werkzeuge des Assistenten, die Dateien schreiben oder bearbeiten. Ein **Shell**-Befehl als Administrator fragt immer erneut nach dem Passwort, egal welcher Wert: Wenn er endet, wird alles beendet, was er laufen ließ, und `sudo -k` lässt sudo das Passwort vergessen ([[guards#fence]]).

## Programme mit zusätzlichen Rechten {#setuid}

Ein Programm mit einem **setuid**- oder **setgid**-Bit läuft mit den Rechten seines Besitzers, wer auch immer es startet. So funktioniert `sudo`,
und so funktionieren auch viele Angriffe. Deshalb ist die Liste geschlossen:
{{file:board/osyr/rootfs-overlay/usr/share/osyr/privileged-programs.txt}} nennt die wenigen, die das Image hat:
`newuidmap` und `newgidmap` (für [[glossary#rootless|rootlose]] Container), `sudo`, den Starthelfer von D-Bus und `unix_chkpwd` von PAM. Die Datei
sagt, welche das Bit verloren haben und wann (`passwd` zum Beispiel in v0.60.0: Das Passwort einer Person ist auch der Schlüssel ihres Homes,
sodass nur `osyr-homekey` es ändert). Eine neue Zeile braucht eine schriftliche Begründung. Drei Dinge vergleichen die Liste mit der Wirklichkeit: ein
Test des gebauten Images, ein Test des gestarteten Images und die Prüfung `admin.privileged_programs` auf dem laufenden
Computer.

## Geräte und kleine Dateien {#devices}

- {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/71-osyr-uaccess.rules}} versieht Ton-, Kamera- und Grafikgeräte mit dem Tag
  `uaccess`: [[glossary#logind|logind]] gibt der Person Zugriff, deren Sitzung am Bildschirm aktiv ist, und nimmt ihn weg, wenn diese
  Sitzung nicht die aktive ist. Personen werden also **nicht** in die Gruppen `audio`, `video` oder `render` aufgenommen, und eine Person, die
  abgemeldet ist oder hinter der Sitzung einer anderen gesperrt ist, kann das Mikrofon oder die Kamera nicht öffnen.
- {{file:board/osyr/rootfs-overlay/etc/pam.d/sshd}} ist die SSH-Datei von [[glossary#buildroot|Buildroot]] mit einer Änderung: kein `nullok`, sodass ein Konto
  mit leerem Passwort sich nicht über SSH anmelden kann.
- {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-avahi.conf}} lässt jeden Drucker und Scanner über Avahi *suchen*,
  aber nur root darf einen Dienst *veröffentlichen*: Ein Programm der Person kann im lokalen
  Netz nichts ankündigen.

## Ordner, die die Programme schließen {#folders}

**Eigene Ordner.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ownfolders.py}} kennt die eigenen Ordner von OSYR und Falken
in einem Home (`FOLDERS`, etwa `.config/osyr`). `makedirs` legt jeden Ordner, den es erzeugt, mit Modus 0700 an (das `os.makedirs` von Python
gibt den Modus nur dem letzten). `close` läuft als root aus `osyr-getty` bei jedem Start und schließt alle,
die eine ältere Version offen gelassen hat. Es öffnet jeden Ordner mit Namen vom offenen Home aus, ohne je einem Link zu folgen, und ändert
den Modus über den offenen Ordner: Ein an seine Stelle gelegter Link kann root nicht woandershin schicken. Das Home selbst ist schon
0700, dies ist also eine zweite Sperre.

**Wer an der Tastatur sitzt.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/seat.py}} beantwortet „Wer ist die Person am
Bildschirm?“ für Dienste, die als root laufen und niemanden fragen können. `active_person` fragt logind nach der aktiven lokalen Sitzung auf
`seat0` und gibt die Person zurück, oder nichts, wenn niemand angemeldet ist oder nur der Anmeldebildschirm. `is_admin` und
`in_group` lesen die Kontodateien. Es schaut nie in ein Home. Die Update-Meldung nutzt es ([[updates]]: Ein Update ist
Sache der Administratoren) und ebenso der Datenträger-Einhänger.

## osyr security status {#status}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secstatus.py#status}} ist der Befehl. `secchecks.py` ist die Liste.

```sh
osyr security status            # a score for each category, and what fails
osyr security status network    # one category
osyr security status --all      # what passes too
osyr security list              # every check and the value it expects; reads nothing
```

### Eine geschlossene Liste von Prüfungen {#checks}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/secchecks.py#check}} ist ein Dekorator. Jede Prüfung hat eine ID mit ihrer
Kategorie (`kernel.ptrace_scope`), einen Titel, den erwarteten Wert, einen Satz zur Behebung und eine **Sonde**: eine kleine Funktion, die
eine Sache liest und `(state, found)` antwortet. Es gibt 62 Prüfungen in sieben Kategorien (`CATEGORIES`):

| Kategorie | Prüfungen | Beispiele |
| --- | --- | --- |
| boot | 11 | Home verschlüsselt, Datenträgerverschlüsselung stark, kein Weg an der Anmeldung vorbei in der Kernel-Befehlszeile, kein Swap auf dem Datenträger |
| kernel | 12 | die meisten Einstellungen der sysctl-Datei oben, zufällige Speicheraufteilung (ASLR), signierte Kernel-Module |
| network | 8 | Firewall läuft, Input- und Forward-Policy drop, nichts lauscht, Redirects aus |
| login | 16 | kein Werkspasswort, Sperre nach falschen Passwörtern, keine leeren Passwörter, SSH aus oder nur mit Schlüsseln, das Home jeder Person verschlüsselt und geschlossen |
| admin | 6 | Einstellungen von sudo fest, nur die mitgelieferten Befehle ohne Passwort, root gesperrt, nur die aufgelisteten setuid-Programme |
| updates | 4 | Signierschlüssel geschützt, nur https, nicht im Testmodus, Systemdateien gehören root und sind geschlossen |
| assistant | 5 | das Modell lauscht nur auf diesem Computer und ist nur über seinen Wächter erreichbar |

Eine Sonde antwortet mit einem von vier Zuständen: `pass`, `fail`, `unknown` (nicht lesbar: „needs sudo“ oder der Name einer
Ausnahme) und `na` (trifft nicht zu: kein UEFI, kein Installationsvermerk auf dem USB-Stick, kein SSH). **Eine Sonde wirft nie aus `run`
heraus**: Eine Ausnahme wird zu `unknown`, und die anderen laufen weiter. Vier Prüfungen (Secure Boot, ein nur lesbares System, Kernel-
Lockdown, signierte Module) sind `ships=False`: in `docs/SECURITY-PLAN.md` geplant, aber nicht im Image. Sie lesen trotzdem
den echten Wert, sodass sie bei einem OSYR normalerweise durchfallen (oder `na`/`unknown` sind, wie Secure Boot ohne UEFI), und die
Ausgabe nennt den Abschnitt des Plans, der sie behandelt (`plan_label`).

### Lesen, ohne etwas zu berühren {#reading}

Jede Sonde liest über ein Präfix, `OSYR_SEC_ROOT` (`P`), sodass Tests und der Benchmark auf einem erfundenen Baum laufen können und
nie auf dem echten Rechner. Programme, die sie ausführen muss (`systemctl`, das Lesen der Firewall), laufen über eine Funktion, `command`: Auf
einem echten System führt sie sie mit vollem Pfad aus, weil dem `PATH` der Person nicht vertraut wird; mit einem Präfix antwortet sie nur
aus einer Datei im Baum. Die eine passwortlose Regel, die die Prüfung nutzt, ist `nft list ruleset`.

Nichts Persönliches kommt je in `found`: nur Anzahlen, Zahlen, feste Wörter und Namen von Systemdateien. Ein Befund über
Personen sagt, wie viele, nie welche. Ein Administrator wird über jede Person gezählt; eine gewöhnliche Person nur über die
eigene Zeile, sodass sie nichts über jemand anderen erfährt.

### Die Punktzahl {#score}

`summarize` und `score` in `secstatus.py` berechnen, pro Kategorie und für den ganzen Computer, den **Prozentsatz der gelesenen Einstellungen,
die gelten**: bestanden von (bestanden + durchgefallen), auf die nächste ganze Zahl gerundet. `unknown` und `na` zählen nicht.
Der Text sagt immer „this counts settings, it is not a guarantee“ (dies zählt Einstellungen, es ist keine Garantie). Diese Formulierung wurde hinzugefügt, weil der Assistent früher
„89/100“ als Note dafür las, wie sicher der Computer ist.

Der Befehl gelingt, sobald die Prüfungen gelaufen sind. Eine niedrige Punktzahl ist kein Fehler. Der einzige Fehler ist `NO_SYSTEM`: weder
`/etc/passwd` noch `/proc/cmdline` existiert, etwa wenn ein falsches `OSYR_SEC_ROOT` sonst wie ein Computer läse, auf dem
alles fehlt. Sind einige Prüfungen `unknown` und ist der Aufrufer nicht root, sagt der Hinweis, dass die Person
`sudo osyr security status` in einem Terminal ausführen kann, um sie einzubeziehen, und dass der Assistent es nicht tun soll.

:::why
Die Prüfung ist so gebaut, dass man ihr glauben kann. Sie liest Zustand, nicht Absichten; sie sagt „konnte nicht gelesen werden“, statt zu
raten; sie verändert nie, was sie misst; und ihre Punktzahl ist als Zählung formuliert. Ein Sicherheitswerkzeug, das für nichts 100 meldet, ist
schlimmer als keines.
:::

## Was das nicht leistet {#limits}

- Es repariert nichts. Jede durchfallende Prüfung hat einen `fix`-Satz, dem eine Person folgen kann.
- Es liest Einstellungen, kein Verhalten: Es kann nicht erkennen, dass ein Programm kompromittiert ist.
- Es deckt weder die eigenen Entscheidungen des Assistenten ([[guards]]) noch die Verschlüsselung eines Homes über das hinaus ab, was der Schlüsselhelfer
  meldet ([[people-and-homes]]).
- Vier geplante Schutzmaßnahmen sind noch nicht im Image (oben).
