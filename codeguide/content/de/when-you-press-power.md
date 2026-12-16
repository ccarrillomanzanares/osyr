---
id: when-you-press-power
title: Was passiert, wenn man den Einschaltknopf drückt
summary: Von der Firmware bis zum Anmeldebildschirm, Schritt für Schritt: GRUB, der Kernel, systemd, das verschlüsselte /home, der Zustand der Maschine und die Anmeldung auf tty1.
commit: d7fdc456
---

Dieser Ablauf folgt einem Start des Computers, vom Einschaltknopf bis zum Anmeldebildschirm. Es gibt zwei Fälle, und die
Schritte sagen, um welchen es geht: **der USB-Stick** und **eine installierte Festplatte** (die ein verschlüsseltes `/home` haben kann).
Jeder Schritt nennt das Programm in Fettschrift. Die Bausteine werden in [[boot-and-slots]] und
[[install-and-first-start]] erklärt; der letzte Schritt übergibt an [[when-you-log-in]].

## Firmware und GRUB {#grub}

1. Die **Firmware** (BIOS oder UEFI) sucht etwas zum Starten. Auf einem BIOS-Computer liest sie den ersten Sektor des Datenträgers,
   der den Anfang von [[glossary#grub|GRUB]] enthält (`boot.img`), und der lädt den Kern von GRUB aus der Lücke direkt vor Partition 1. Auf einem UEFI-
   Computer startet sie `EFI/BOOT/BOOTX64.EFI` von der FAT-Partition. Das Image hat beides, sodass derselbe Stick auf beiden funktioniert
   ([[build-and-image#image]]).
2. **GRUB**, der Bootloader, findet seine eigenen Dateien mit dem in ihn eingebauten Text. Das GRUB des Sticks sucht
   `/boot/grub/grub.cfg` ({{file:board/osyr/grub-embed.cfg}}); das GRUB der installierten Festplatte sucht `/osyr/grub/grub.cfg`
   ({{file:board/osyr/grub-embed-disk.cfg}}), sodass sich beide nie vermischen, wenn beide angesteckt sind.
3. Auf dem **Stick** liest GRUB {{file:board/osyr/grub.cfg}}. Das Menü ist versteckt und das Timeout ist 0, sodass es den Eintrag „OSYR“
   sofort startet: den Kernel `/boot/bzImage` der ersten Partition, mit `root=PARTUUID=a105a105-02`.
4. Auf einer **installierten Festplatte** liest GRUB die `grub.cfg`, die {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}
   geschrieben hat. Es liest `slot` und `try` aus `grubenv`. Ist `try` gesetzt, nutzt es diesen Slot **und löscht `try` sofort**, sodass eine neue
   Systemversion nur einmal ausprobiert wird. Dann lädt es `/boot/bzImage` vom gewählten Root (A oder B) mit
   `root=PARTUUID=<signature>-02` oder `-03` und `panic=10`. Kann dieser Eintrag nicht laden, geht GRUB zum anderen Root über.

## Der Kernel {#kernel}

5. Der **Linux-Kernel** startet. OSYR hat kein [[glossary#initramfs|initramfs]], deshalb sind die Treiber, die zum Finden des Datenträgers nötig sind (SATA, NVMe, USB, ext4),
   in den Kernel selbst eingebaut ([[build-and-image#kernel]]). Er wartet auf das mit `root=` benannte Gerät (`rootwait`), hängt es
   les- und schreibbar ein und startet **systemd** als erstes Programm.

## systemd fährt die Maschine hoch {#systemd}

6. **systemd** liest die Unit-Dateien und das Preset {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}}.
   Das meiste Folgende startet parallel; nur die in den Units festgelegte Reihenfolge ist fix.
7. **Auf einer verschlüsselten installierten Festplatte** liest `cryptsetup` von systemd `/etc/crypttab`. Es **fragt nach der Startpassphrase** an der
   Konsole (oder dem [[glossary#recovery-key|Wiederherstellungsschlüssel]]), fragt erneut, wenn sie falsch getippt wurde, und öffnet das [[glossary#luks|LUKS]]-Volume als `/dev/mapper/home`. Dann wird `/home`
   eingehängt (`nosuid,nodev`). Nichts anderes wartet hier auf eine Person: Das ist die Passphrase des Haushalts, keine Anmeldung.
8. **osyr-zram** legt komprimierten Swap im RAM an, die Hälfte des Speichers bis zu 8 GiB, bevor der Modelldienst startet.
9. **osyr-growroot**, nur auf dem **Stick**: Ist das Gerät größer als das Image, wachsen die zweite Partition und ihr ext4, um
   es zu füllen. Auf einer installierten Festplatte tut es nichts, ebenso wenn der Stick schon voll ist. Seine Sicherheitsprüfungen stehen in
   [[boot-and-slots#growroot]].
10. **osyr-private-state**, nur auf einer **verschlüsselten installierten Festplatte**, läuft als Teil von `sysinit.target`: nachdem `/home` offen ist und
    bevor das Journal, WLAN, Bluetooth, cron und das Modell starten. Es bindet die Ordner von `/home/.osyr-state` auf
    `/var/lib/iwd`, `/var/lib/bluetooth`, `/var/spool/cron`, `/var/log/journal` und den Cache des Modells und verschiebt zuvor jede im Klartext
    verbliebene Kopie. Die Bedingung der Unit ist `osyr-private-state --check`, das in `/etc/osyr/install.conf` nach `ENCRYPTED=yes` sucht
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}).
11. Die gewöhnlichen Dienste starten: die Firewall (bevor irgendein Netz existiert), die Netzwerk- und Bluetooth-Dienste, `osyr-version-sync`
    (das Versionslabel), die Werkspasswort-Prüfung (sie hinterlässt `/run/osyr/factory-password`, wenn ein Konto noch
    das Passwort `osyr` hat), der Aufräumlauf (`sweep`), der die Homes von Personen sperrt, die nicht angemeldet sind, und `cron`.
12. **osyr-llama** startet den lokalen Modellserver ([[model-server]]) ohne Netz, der nur an einem privaten Socket lauscht. Andere
    Programme erreichen ihn über den Wächter, an dessen Socket systemd ab hier ebenfalls lauscht. Das Modell lädt im Hintergrund:
    die Anmeldung wartet nicht darauf.
13. Auf einer installierten Festplatte startet **osyr-boot-ok** (`osyr update image confirm`). Bei einem gewöhnlichen Start sieht es, dass der
    laufende Slot schon der gute ist, und endet sofort. Beim Probestart einer neuen Version **wartet** es, bis sich eine Person
    anmeldet, und markiert den neuen Slot nur als gut, wenn der Desktop und das Modell dann funktionieren ([[updates]]). Ist dieser Start ein Probestart einer neuen Version und das System fällt in den Notfallmodus, führt dieser Modus zuerst
    `osyr update image fallback` aus, das in die vorherige Version neu startet ([[when-power-fails-during-update]]).

## Die Anmeldung auf tty1 {#login}

14. `getty@tty1` startet **osyr-getty** statt des üblichen `agetty` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}). Es
    entscheidet zuerst, wie angemeldet wird. Gibt es **keine `install.conf` und kein `/home` in fstab** (der Stick), startet es `agetty` mit einer
    automatischen Anmeldung der Person `osyr`, und der Desktop folgt sofort ([[login-and-session]]). Auf einer **installierten Festplatte**
    meldet es nie von selbst an: Es führt den Aufräumlauf über die Homes aus, schreibt die Liste der Personen und startet **greetd** mit dem grafischen Anmelde-
    bildschirm. Schlägt das irgendwie fehl, fällt es auf eine Textanmeldung auf [[glossary#tty1|tty1]] zurück.
15. Beim ersten Start führt die erste Anmeldung der Person `osyr-firstboot` im ersten Fenster aus ([[install-and-first-start]]). Der
    Rest der Geschichte, vom Passwort bis zum Desktop, ist [[when-you-log-in]].

:::note
War der vorige Start ein **Probestart** einer neuen Version und hat er nicht funktioniert, beginnt der Weg zurück bei Schritt 4:
`try` wurde schon gelöscht, sodass GRUB `slot` startet, die alte gute Version. Das schützt den Computer vor einem schlechten
Update, und [[when-power-fails-during-update]] folgt dem Schritt für Schritt.
:::
