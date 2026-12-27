---
id: boot-and-slots
title: Start, GRUB und die zwei System-Slots
short: Start & A/B-Slots
summary: Was zwischen dem Einschaltknopf und der Anmeldung läuft: GRUB wählt Slot A oder B, der Kernel, systemd und die Dienste, die die Festplatte und den Zustand der Maschine vorbereiten.
commit: 27f25347
---

## Warum es diesen Baustein gibt {#why}

Zwischen dem Einschaltknopf und dem Anmeldebildschirm durchläuft ein Computer mehrere Programme, von denen jedes das nächste startet: die Firmware, ein **Bootloader** ([[glossary#grub|GRUB]]), der Linux-Kernel und **systemd**, das Programm, das jeden Dienst startet. OSYR ändert in dieser Kette drei Dinge, und jedes hat seinen eigenen Code:

- **Zwei Kopien des Systems.** Ein Update darf den Computer nie so zurücklassen, dass er nicht mehr startet. Deshalb enthält eine installierte Festplatte zwei vollständige Systeme, **Slot A** und **Slot B**. Eines ist „gut“, das andere bekommt das Update. GRUB wählt, welches gestartet wird, und eine neue Version wird **einmal** ausprobiert, bevor ihr vertraut wird.
- **Kein initramfs.** Viele Linux-Systeme starten ein kleines erstes System (ein *[[glossary#initramfs|initramfs]]*), das die Festplatte findet und entsperrt. OSYR hat keins: Der Kernel selbst bindet die Wurzel ein. Die Wurzel kann also nicht verschlüsselt sein, und was privat bleiben muss (WLAN-Schlüssel, das Journal), wird nach dem Start auf das verschlüsselte `/home` verlegt.
- **Ein Image für jeden Stick und jede Festplatte.** Auf dem USB-Stick und auf einer installierten Festplatte werden dieselben Dateien benutzt. Der Stick wächst, bis er das Gerät füllt, und die Festplatte hat ihr eigenes Layout.

Dieses Kapitel erklärt den Code dieser drei Dinge. Wer einen Slot füllt (das Update), steht in [[updates]]; wie die Festplatte überhaupt entsteht, steht in [[install-and-first-start]]; der ganze Weg der Reihe nach, als Schritte, steht in [[when-you-press-power]].

## Die zwei Festplatten: Stick und installiert {#layouts}

| | USB-Stick (und die OVA) | Installierte Festplatte |
| --- | --- | --- |
| Partition 1 | FAT-Boot-Partition: GRUB für UEFI, `boot/bzImage` (der Kernel), `boot/grub/grub.cfg` | ESP, FAT32, 256 MB: `EFI/BOOT/BOOTX64.EFI`, `osyr/grub/grub.cfg`, `osyr/grub/grubenv` |
| Partition 2 | das System (ext4) | Wurzel **A** (ext4) |
| Partition 3 | keine | Wurzel **B** (ext4) |
| Partition 4 | keine | `/home`, mit LUKS2 verschlüsselt, außer die Person hat sich dagegen entschieden |
| Wo der Kernel liegt | auf Partition 1 | in jeder Wurzel, als `/boot/bzImage` |
| Anmeldung | automatisch, als Person `osyr` | immer mit Passwort ([[login-and-session]]) |

Der Stick wird von [[build-and-image]] gebaut; die installierte Festplatte entsteht durch `osyr-install` ([[install-and-first-start]]). Code, der wissen muss, auf welcher von beiden er läuft, sucht nach `/etc/osyr/install.conf`, einer Datei, die nur `osyr-install` schreibt.

## GRUB: drei kleine Dateien {#grub}

GRUB wird zweimal gebaut, und die beiden Builds unterscheiden sich nur darin, nach welcher Datei sie suchen, um ihre eigene Festplatte zu finden:

- {{file:board/osyr/grub-embed.cfg}} ist in das GRUB des Sticks eingebaut. Es sucht nach der Datei `/boot/grub/grub.cfg` und setzt `prefix` auf diesen Ordner.
- {{file:board/osyr/grub-embed-disk.cfg}} ist in das GRUB der installierten Festplatte eingebaut. Es sucht stattdessen nach `/osyr/grub/grub.cfg`.

Die unterschiedlichen Namen sind Absicht: Sind ein Stick und eine installierte Festplatte gleichzeitig eingesteckt, startet jede ihr eigenes System und beide werden nicht verwechselt. Das GRUB der Festplatte wird von `post-build.sh` gemacht (siehe [[build-and-image#postbuild]]). „Eingebaut“ heißt, dass der Text Teil des GRUB-Programms selbst ist, sodass GRUB weiß, wo es suchen muss, bevor es irgendeine Festplatte lesen kann.

Auf dem Stick ist das Menü {{file:board/osyr/grub.cfg}}. `post-image.sh` ersetzt `@ROOT@` durch `PARTUUID=a105a105-02` (die Signatur der Festplatte und Partition 2). Es hat `timeout=0` und ein verstecktes Menü: Der Computer startet sofort. Ein Kommentar darin sagt, man solle die Umschalttaste halten, um das Menü zu sehen. Es gibt zwei Einträge: „OSYR“ (`quiet loglevel=3`, mit der Konsole sowohl auf der seriellen Schnittstelle als auch auf dem Bildschirm) und „OSYR (recovery)“, der `systemd.unit=rescue.target` startet, einen minimalen Textmodus.

## Die Slots: slots.py {#slots}

Auf der installierten Festplatte ist das Menü keine feste Datei. Es wird **vom Code geschrieben**: Die Funktion {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}} in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py}} liefert den Text, und sowohl `osyr-install` (beim ersten Mal) als auch `osyr update image` (später) legen ihn in `osyr/grub/grub.cfg` auf der [[glossary#esp|ESP]] ab. Ihr werden die Signatur der Festplatte und die UUIDs der beiden Wurzeln übergeben.

Den Zustand, den GRUB zwischen den Starts behält, enthält eine kleine Datei daneben, `grubenv` (1024 Bytes, der GRUB-„Umgebungsblock“). Sie hat zwei Variablen:

| Variable | Bedeutung |
| --- | --- |
| `slot=a` oder `b` | die **gute** Wurzel: die, die immer startet |
| `try=a` oder `b` | diese **andere** Wurzel **einmal** starten: die frisch aktualisierte. Meistens leer. |

Was die erzeugte `grub.cfg` bei jedem Start tut, der Reihe nach:

1. Sie setzt `default="0"` und `fallback="1"`, ein verstecktes Menü mit `timeout="0"`.
2. `load_env` liest `slot` und `try` aus `grubenv`. Sie beginnt mit dem guten Slot.
3. Ist `try` nicht leer, startet sie stattdessen diesen Slot und **leert `try` sofort** (`save_env`), noch bevor der Kernel geladen wird. So wird die neue Version genau einmal ausprobiert.
4. Sie setzt die Variablen für die gewählte Wurzel: `PARTUUID=<Signatur>-02` für A oder `-03` für B, und die andere als „vorherige“.
5. Menüeintrag 0, „OSYR“, findet die gewählte Wurzel über die UUID ihres Dateisystems, lädt das `/boot/bzImage` dieser Wurzel und startet es mit `root=PARTUUID=...`, `rootwait rw`, `panic=10`, `quiet loglevel=3`. Lässt sich Eintrag 0 nicht einmal laden, geht GRUB zum `fallback`-Eintrag 1, „OSYR (previous version)“ (vorherige Version), der die andere Wurzel ist. Eintrag 2 ist „OSYR (recovery)“.

`panic=10` lässt den Kernel zehn Sekunden nach einem Absturz neu starten, sodass eine neue Version, die in Panik gerät, den Computer nicht aufhängt: Der nächste Start, bei dem `try` schon geleert ist, geht zurück zum guten Slot.

Wie eine neue Version gut wird, ist Aufgabe des Updates. Der Kommentar am Anfang von `slots.py` sagt es an einer Stelle: `osyr-boot-ok` macht aus `try` den `slot`, sobald die Person sich angemeldet hat und der Desktop gestartet ist; schlägt davor etwas fehl (der Kernel lädt nicht, Panik, Notfallmodus, kein Desktop nach der Anmeldung, ein Neustart), geht der nächste Start zurück zu `slot`. Das erklären [[updates]] und [[when-power-fails-during-update]]. Ein letztes Sicherheitsnetz liegt in den Dateien dieses Kapitels: {{file:board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/osyr-fallback.conf}} führt `osyr update image fallback` vor dem Notfallmodus von systemd aus. War es ein Probestart, sagt es das, wartet zehn Sekunden und startet in die vorherige Version neu.

Die anderen Funktionen von `slots.py` sind die kleinen Werkzeuge, die das Update benutzt:

| Funktion | Was sie tut |
| --- | --- |
| `grubenv(slot, try_)` und `read_grubenv` | erzeugen und lesen den 1024-Byte-Block (eine Kopfzeile, die zwei Variablen, dann `#`-Auffüllung) |
| `write_grubenv` | schreibt **an Ort und Stelle**, über dieselben Blöcke der Datei, weil GRUBs eigenes `save_env` über die Blöcke der Datei schreibt (der Docstring: „same blocks“) |
| `running()` | sagt, welcher Slot gerade läuft: liest `root=PARTUUID=<Signatur>-02` oder `-03` aus `/proc/cmdline`. Sie löst `SlotError` aus, auf dem Stick oder wenn die Festplatte nicht die installierte ist (`DISK_ID` in `install.conf`) |
| `part(sig, n)` | das Gerät der Partition *n* dieser Festplatte, über PARTUUID. Fehlen die Links von udev (Notfallmodus), liest sie die Festplattensignatur, 4 Bytes bei Offset 440 jeder Festplatte |
| `other(slot)` | der andere Buchstabe |

:::why
`grubenv` ist eine kleine Datei fester Größe, 1024 Bytes, die GRUB liest und die GRUB selbst neu schreibt (`save_env`, um `try` zu leeren). Ein Slot-Wechsel sind daher nur zwei Variablen, und ein halb geschriebenes Update kann kein halb geschriebenes System zum guten machen: `slot=` wird erst nach einer echten Anmeldung geändert (`osyr-boot-ok`) oder durch ein ausdrückliches `keep` oder Rollback, nie durch das Kopieren von Dateien.
:::

## growroot: der Stick nimmt das ganze Gerät {#growroot}

`osyr.img` ist klein: eine Boot-Partition von 64 MB und eine Wurzel von 7 GB. Ein Stick mit 32 oder 64 GB würde den Rest verschwenden, und der Home-Ordner der Person und die Box ([[the-box]]) liegen in dieser Wurzel. Also führt bei jedem Start {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service}} das Programm {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot}} aus, das `main()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py}} aufruft. Die Unit läuft, nachdem die Wurzel les- und schreibbar eingebunden ist und bevor Benutzersitzungen beginnen, und `multi-user.target.d/10-osyr-growroot.conf` lässt das Target sie anfordern.

Der Code ist auf Sicherheit gebaut, denn er schreibt die Partitionstabelle der Festplatte um, von der er läuft. Alles steckt in `plan()`, einer Funktion, die aus dem Vorhandenen entscheidet und keine Ein- oder Ausgabe macht. Sie tut **nichts**, wenn nicht all dies zutrifft:

- Die Wurzel ist Partition 2 einer Festplatte mit MBR-Tabelle, deren Kennung die eigene des Images ist, `0xa105a105` (`USB_DISK_ID`; der Installer gibt jeder Festplatte eine zufällige), mit genau zwei Partitionen: zuerst die ESP (Typ `ef`) und zuletzt die Wurzel (Typ `83`);
- es gibt keine `/etc/osyr/install.conf`, es ist also keine installierte Festplatte;
- das Gerät hat mindestens 64 MiB mehr als die Partition (`MIN_GAIN`): Sie verkleinert nie etwas;
- das Gerät ist ehrlich in seiner Größe. Manche gefälschten USB-Sticks behaupten 64 GB, fassen 8 GB und schlagen, was sie nicht speichern können, zum Anfang zurück. `repeats()` liest 4 KiB bei 8, 16, 32 GiB ... und vergleicht jede mit den ersten 4 KiB der Festplatte. Ist eine gleich oder schlägt ein Lesen fehl, wird der Stick **nicht vergrößert**, denn ein Wachsen in den zurückgeschlagenen Bereich würde seinen Anfang überschreiben.

Wenn alles in Ordnung ist, hat der Plan bis zu drei Schritte in dieser Reihenfolge: `write_table` (die Partition behält ihren Anfang, nur ihr Ende wandert, mit `sfdisk`), `tell_kernel` (dem Kernel wird mit dem Aufruf `BLKPG` die neue Größe einer eingebundenen Partition mitgeteilt) und `resize2fs` (ext4 wächst im eingebundenen Zustand). Jeder Schritt schaut auf das, was wirklich da ist, nicht auf ein Flag, sodass ein abgebrochener Start vom nächsten zu Ende gebracht wird. Eine Zeile geht ins Journal und sagt, was gefunden und getan wurde. Bei einem Fehler endet die Unit mit einem Fehler.

## Der private Zustand: privstate.py {#privstate}

Auf einer installierten Festplatte ist nur `/home` verschlüsselt; die Wurzel ist eine einfache Kopie des öffentlichen Images. Aber das System schreibt einige persönliche Dinge unter `/var`: die WLAN-Passwörter (`iwd`), Bluetooth-Kopplungsschlüssel, Crontabs, das Journal und den gespeicherten Prompt des lokalen Modells, der die Merknotizen der Person enthält. Blieben sie dort liegen, stünden sie unverschlüsselt auf der Wurzel.

Der Entwurf: Jeder dieser Ordner liegt in einem **Speicher**, `STORE = /home/.osyr-state`, einem Ordner von root (Modus 0700) auf dem verschlüsselten Volume. Bei jedem Start **bind-mountet** der Dienst jeden davon an seinen gewohnten Platz (ein *[[glossary#bind-mount|Bind-Mount]]* lässt denselben Ordner unter einem zweiten Pfad erscheinen). Die Programme merken nichts. `PLACES` listet sie auf:

| Platz | Name im Speicher |
| --- | --- |
| `/var/lib/iwd` | `iwd` |
| `/var/lib/bluetooth` | `bluetooth` |
| `/var/spool/cron` | `cron` |
| `/var/log/journal` | `journal` |
| `/var/cache/private/osyr-llama` | `llama-cache` |

Der Speicher hat außerdem einen Ordner `homekeys`, root-eigen, 0700, für die Schlüssel der einzelnen Personen ([[people-and-homes]]).

Die Unit {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service}} startet das Programm {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}, das `main()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}} aufruft. Seine Reihenfolge ist wichtig und steht in der Unit: **nachdem** `/home` offen ist, **bevor** das Journal von `/run` nach `/var/log/journal` umzieht, und vor `iwd`, `bluetooth`, `crond` und `osyr-llama`. Beim Herunterfahren hält sie nach diesen an und hebt die Bindung auf, sodass `/home` geschlossen werden kann. `RefuseManualStop=yes` ist gesetzt, weil ein Anhalten von Hand den laufenden Diensten die WLAN-Schlüssel und das Journal unter den Füßen wegnähme. Sie wird von `sysinit.target` über eine Drop-in-Datei angefordert (siehe den Abschnitt „Drop-ins und das Preset“ unten).

Auf dem Stick oder bei einer unverschlüsselten Installation geschieht nichts: Das `ExecCondition` der Unit führt `osyr-private-state --check` aus, das nur gelingt, wenn `install.conf` `ENCRYPTED=yes` sagt (`encrypted()`).

Was `setup()` für jeden Platz tut:

1. Ist `/home` nicht eingebunden oder der Speicher kein echter Ordner von root ohne Zugriff für andere, tut sie nichts und sagt das. `store_problem()` repariert auch den Modus.
2. Ist der Platz schon ein Mount vom selben Gerät, bleibt er (schon erledigt). Ist dort etwas anderes eingebunden, bleibt es unberührt und wird als fehlgeschlagen gezählt.
3. Enthält der Platz auf der Wurzel noch Dateien im Klartext (der erste Start einer Installation, die vor dieser Funktion gemacht wurde, oder nach der Rückkehr zu einem älteren System), kopiert `place_one()` sie zuerst **in** den Speicher: in einen neuen Ordner, auf die Platte geschrieben (`os.sync()`), an Ort und Stelle umbenannt, und erst dann wird die Klartextkopie geleert. Bricht es auf halbem Weg ab, erledigt der nächste Start den Rest.
4. Hat der Speicher den Ordner schon, aber die Wurzel enthält auch Dateien, wird hinzugefügt, was dem Speicher fehlt, und nichts im Speicher wird ersetzt. Unterscheidet sich eine Datei, wird die ganze Klartextkopie außerdem neben dem Ordner des Speichers aufbewahrt, als `<Name>.from-clear-<Datum>-<Uhrzeit>`. Dann wird die Klartextkopie von der Wurzel entfernt.
5. Sie bind-mountet und mountet dann mit `nosuid,nodev,noexec` neu (`BIND_OPTIONS`). Schreibt journald schon nach `/var/log/journal` (der Dienst startete spät), bittet sie journald zuerst, diesen Ordner loszulassen (`journalctl --relinquish-var`), und danach, erneut zu leeren.

Wurde etwas verschoben, schreibt `mark_other_slot()` den Buchstaben des anderen Slots nach `/var/lib/osyr/private-state-other-slot`, damit `osyr security status` sagen kann, dass der andere Slot noch Klartextkopien enthalten kann ([[security-hardening]]). Fehler werden im Journal gemeldet, gezählt und halten den Start nie auf.

Der Installer benutzt `fill()`, um den Speicher vor dem ersten Start aus dem System des USB-Sticks zu füllen, damit nie etwas Sensibles die unverschlüsselte Festplatte berührt ([[install-and-first-start]]). Orte, die noch kein Dienst erzeugt hat, werden zuerst angelegt, und der Journal-Ordner und die gespeicherten Prompts des Modells kommen leer an ([[install-and-first-start#steps]]).

## zram: komprimierter Speicher {#zram}

Das Modell belegt den Großteil des Speichers eines 8-GB-Computers, und es gibt keine Swap-Partition. Ohne Hilfe friert das System ein oder der Kernel beendet etwas, wenn der Speicher voll wird. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-zram}} (`start`/`stop`, aufgerufen von {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service}}) erzeugt **zram**: Swap-Platz, der im RAM liegt und komprimiert ist (etwa 2 zu 1), sodass wenig benutzter Speicher zusammengepresst statt verloren wird. Das Skript lädt das Modul `zram`, setzt die Größe auf **die Hälfte des Speichers, höchstens 8 GiB**, führt `mkswap` und `swapon -p 100` aus. Es tut nichts, wenn `/etc/osyr/zram.disable` existiert. {{file:board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf}} setzt `vm.swappiness = 150` und `vm.page-cluster = 0`: früh nutzen, eine Seite nach der anderen, weil Komprimieren im RAM billiger ist als eine Festplatte zu lesen. Die Unit ist vor `swap.target` und `osyr-llama.service` eingeordnet. Ein Kommentar darin hält einen echten Fehler fest: Ein `After=local-fs.target` erzeugte einmal eine Schleife in der Startreihenfolge, und systemd ließ den Mount von `/tmp` fallen.

## Das Versionslabel {#version-sync}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service}} führt bei jedem Start `osyr version --sync` aus. Ein System kann allein durch Code aktualisiert werden ([[updates]]), und dann muss die in `/etc/osyr/build-info` und `os-release` geschriebene Version dem Code folgen, der wirklich da ist. Das `-` vor dem Befehl bedeutet, dass ein Fehler nur eine Warnung im Journal ist und den Start nie scheitern lässt.

## Drop-ins und das Preset {#dropins}

Zwei systemd-Mechanismen sind dafür wichtig, wie Dienste starten.

**Drop-ins.** Ein Code-Update liefert *Dateien*, aber nicht die Links, die `systemctl enable` erzeugt. Ein Dienst, der auf einem schon installierten System starten muss, wird also über eine kleine Datei in einem Ordner `*.target.d/` angefordert, die eine einfache Datei ist:

| Datei | Wirkung |
| --- | --- |
| `sysinit.target.d/10-osyr-private-state.conf` | `Wants=osyr-private-state.service` |
| `multi-user.target.d/10-osyr-growroot.conf` | `Wants=osyr-growroot.service` |
| `multi-user.target.d/10-osyr-factory-check.conf` | `Wants` die Prüfung des Werkspassworts ([[install-and-first-start]]) |
| `multi-user.target.d/10-osyr-bt-note.conf` | `Wants=osyr-bt-note.service`, die Aufzeichnung des Bluetooth-Adapters bei jedem Start ([[everyday-tools#net-bt]]) |
| `emergency.service.d/osyr-fallback.conf` | der Fallback, der unter „Die Slots“ beschrieben ist |

**Das Preset.** {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}} sagt systemd, welche Dienste standardmäßig an sind. Es deaktiviert `sshd` (die Person des USB-Sticks hat ein allgemein bekanntes Passwort), die System-Dienste von [[glossary#pipewire|PipeWire]] (sie laufen stattdessen pro Person) und den eigenen Dienst von CUPS (er startet über seinen Socket, wenn ein Programm fragt). Es aktiviert die Firewall, das Energieprofil und die Leistungsgrenze des Prozessors ([[diagnostics#power-limit]]), die Versionssynchronisierung, die tägliche Update-Prüfung, `osyr-boot-ok`, `osyr-boot-rearm` ([[updates#trial]]), die Prüfung des Werkspassworts, [[glossary#zram|zram]], die Überwachung von Plattenfehlern (`osyr-diskwatch`), den WLAN-Sucher (`osyr-wififind`, [[everyday-tools#wififind]]), den Modell-Wächter und die zwei Proxy-Sockets, die bei Bedarf die Vision- und [[glossary#embedding|Embedding]]-Server starten ([[model-server]]), den Timer des homekey-Aufräumlaufs und die Konten-Zusammenführung ([[people-and-homes]]), die tägliche Prüfung des anderen Browsers ([[the-box#other-browser]]), Avahi und den CUPS-Socket.

## Was nicht getan wird {#limits}

- Die Wurzel ist **nicht verschlüsselt**. Sie ist eine Kopie eines öffentlichen Images; sie enthält nichts Persönliches, weil der persönliche Zustand nach `/home` verlegt wird. Der Weg, auch sie zu verschlüsseln, braucht ein initramfs und ist ein Plan, kein Code.
- Kernel und GRUB werden beim Start nicht verifiziert: Nichts prüft, dass es die installierten sind.
- `grubenv` ist eine einfache Datei auf der ESP, für root lesbar, und jeder mit root kann ändern, welcher Slot startet.
