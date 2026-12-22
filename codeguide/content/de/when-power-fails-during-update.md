---
id: when-power-fails-during-update
title: Was passiert, wenn während eines Updates der Strom ausfällt
summary: Warum ein Abbruch zu jedem Zeitpunkt eines Updates einen Computer hinterlässt, der startet: was wo geschrieben wurde und was der nächste Start tut.
commit: 7da7a167109e
---

Der Akku eines Laptops kann leer werden, oder jemand kann den Stecker ziehen, in jeder Sekunde eines Image-Updates. Dieser Ablauf geht
das Update aus [[when-an-update-arrives]] in derselben Reihenfolge durch und sagt bei jeder Stufe, was auf dem Datenträger liegt und
was der nächste Start tut. Die fett gesetzten Namen sind die Programme, die handeln. Die Bausteine werden in [[updates]] erklärt.

## Drei Regeln, die es sicher machen {#rules}

- **In das laufende System wird nie geschrieben.** Ein Update schreibt nur den *anderen* Slot (A oder B, [[boot-and-slots]]).
- **Eine kleine Datei entscheidet den nächsten Start.** [[glossary#grub|GRUB]] liest `/osyr/grub/grubenv` auf der Boot-Partition
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grubenv}}): `slot` (das gute System) und `try` (dieses
  andere einmal starten). Das Update ändert sie **zuletzt**, und das neue System ändert `slot` erst, nachdem es bewiesen hat, dass es funktioniert.
  Bis dahin ist der Standard das alte System.
- **Was überleben muss, wird vorab geschrieben und ganz ersetzt.** Notizen, Einträge und Kontodateien werden in eine temporäre Datei geschrieben
  und umbenannt (`os.replace`) oder angehängt und synchronisiert (`fsync`), sodass ein Abbruch die alte oder die
  neue hinterlässt, nicht eine halbe. Die einzige Ausnahme ist `grubenv`, mit Absicht an Ort und Stelle geschrieben: GRUB selbst schreibt über die eigenen Blöcke der Datei.

## Stufe für Stufe {#stages}

1. **Die Frage.** `image_check` und die Frage ändern nichts im System: Sie schreiben eine Signaturdatei nach
   `/run` (nach einem Neustart leer) und holen das Code-Repository in seinen Klon, `/var/lib/osyr/src`, um Versionen zu
   vergleichen. *Abbruch hier:* nichts ist geschehen.
2. **Kontoänderungen in das laufende System zusammenführen.** Ist dieses System als veraltet markiert oder hat das andere System Änderungen notiert,
   die nie hierher getragen wurden, führt **image_accounts** die Konten des anderen Slots in dieses System zusammen (`merge_accounts`
   in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#merge_accounts}}). Es schreibt `/etc/subuid` und
   `/etc/subgid`, dann `/etc/shadow`, `/etc/gshadow`, `/etc/group` und **zuletzt** `/etc/passwd` (`ACCOUNT_FILES`), jede
   in eine neue temporäre Datei, die auf den Datenträger geschrieben (`fsync`), über die alte umbenannt und deren Ordner geschrieben wird
   (`_write_table`). Die [[glossary#stale-mark|Veraltet-Markierung]] (`/var/lib/osyr/accounts-stale`) und die Notizen werden erst nach der Zusammenführung entfernt.
   *Abbruch hier:* Jede Datei ist die alte oder die neue, ganz. Bis `passwd` ersetzt ist, kann sich niemand Neues anmelden und
   niemand fehlt, das System ist also für die Anmeldung, wie es war; die vor dem Abbruch geschriebenen Dateien enthalten höchstens Zeilen,
   die noch niemand benutzen kann (ein Passwort, eine Gruppe oder ein Bereich für einen Namen, den `passwd` nicht hat). Die Markierung und die Notizen sind noch
   da, sodass beim nächsten Start **osyr-accounts-merge.service** die Zusammenführung vor jeder Anmeldung erneut ausführt
   ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}); es sieht noch das alte `passwd`,
   entscheidet also dasselbe und beendet die Arbeit. Eine von einer älteren Version abgebrochene Zusammenführung, die `passwd` zuerst schrieb, kann
   eine Person in `passwd` ohne `shadow`-Zeile hinterlassen haben; die wiederholte Zusammenführung findet eine solche Person (gleiche uid und Gruppe auf
   beiden Seiten, hier keine `shadow`-Zeile) und gibt ihr Passwort, eigene Gruppe und Mitgliedschaften, wie bei einer gerade
   hinzugefügten Person ([[updates#accounts-merge]]). Diese Reparatur wird in `tests/image_cases.py` getestet, nicht an einem echten Stromausfall.
3. **Den Probestart-Eintrag löschen.** `clear_trial` entfernt `/home/.osyr-image-trial` unter der Sperre. Das geschieht *bevor* der
   andere Slot berührt wird, sodass `keep` nie einen halb geschriebenen Slot scharf stellen kann. *Abbruch hier:* keine Wirkung darauf, wie der Computer startet.
4. **Den anderen Slot schreiben.** `mkfs.ext4`, dann die Dateien kopiert und heruntergeladen (`fill_tree`) oder das ganze Image
   geschrieben (`write_root`), dann `migrate`, `sync_code` und `enable_units`. Datei für Datei wird das neue Dateisystem synchronisiert (`sync`) und zurückgelesen (`verify_tree`), bevor die
   nächste Stufe beginnt; das ganze Image wird beim Schreiben gehasht und mit `fsync` gesichert. Das dauert Minuten und ist der wahrscheinlichste Zeitpunkt für einen Abbruch. (Der gespeicherte Prompt des lokalen Modells wird unter einem vorläufigen Namen in das neue System kopiert und umbenannt, sodass ein Abbruch höchstens eine verirrte vorläufige Datei in dem Slot hinterlässt, der ohnehin neu geschrieben wird.) Die Datei `/run/osyr/no-idle` hält den Computer währenddessen vom Ruhezustand ab.
   *Abbruch hier:* Der andere Slot ist ein halb geschriebenes Dateisystem, aber `grubenv` wurde nicht berührt: `slot` ist das laufende
   System und `try` ist leer, sodass der nächste Start dasselbe System wie zuvor ist. Zwei Dinge gehen verloren: die vorherige Version
   in diesem Slot (bis das Update erneut ausgeführt wird, kann `rollback` nicht zu ihr zurück) und die verbrachten Minuten. Downloads
   gehen nicht verloren: Das ganze Image setzt dort fort, wo es aufgehört hat (`download`, mit `curl -C -`), und die bereits nach `/home/.osyr-update-objects`
   heruntergeladenen geänderten Dateien bleiben erhalten, wenn ihre Größe stimmt (`fetch_objects`). Ein erneutes Ausführen des Updates
   schreibt den Slot von vorn.
5. **Die Dateien von GRUB schreiben.** `set_boot` schreibt `grub.cfg` unter einem temporären Namen und benennt sie um, dann schreibt es `grubenv`
   an Ort und Stelle (dieselben 1.024 Bytes, `write_grubenv`, mit `fsync`) und führt `sync` aus. *Abbruch vor dem Schreiben von `grubenv`:* wie in
   Stufe 4. *Abbruch danach:* `slot` ist das alte System und `try` das neue, was genau der fertige Zustand ist; der
   Probestart-Eintrag fehlt, aber das confirm des neuen Systems legt seinen eigenen an (Stufe 9). *Abbruch mitten in diesem einen
   Schreiben:* Die Zeilen `slot=` und `try=` liegen in den ersten 40 Bytes der Datei, innerhalb ihres ersten Datenträgersektors; was ein Datenträger
   von einem beim Schreiben unterbrochenen Sektor behält, liegt beim Datenträger, und der Code von OSYR prüft das nicht. `grub.cfg` setzt `slot=a`
   und ein leeres `try` vor `load_env`, sodass diese Werte bleiben, wenn GRUB die Datei gar nicht lesen kann (Verhalten von GRUB,
   auf OSYR nicht getestet): System A startet, das das alte System oder das neue sein kann.
6. **Der Probestart-Eintrag.** `write_trial` schreibt `/home/.osyr-image-trial` (temporäre Datei, Umbenennen) mit dem Zustand `pending`.
   *Abbruch hier:* dasselbe wie bei Stufe 5.
7. **Warten auf den Neustart.** Auf dem Datenträger ändert sich nichts. *Abbruch hier:* Der nächste Start ist der Probestart, was
   der Neustart ohnehin gewesen wäre.
8. **Der erste Start des neuen Systems.** **GRUB** löscht `try` und speichert es (`save_env`), *bevor* es den Kernel lädt. Was
   ab hier auch schiefgeht, der nächste Start ist `slot`, das alte System. Die Kernel-Zeile hat `panic=10`, sodass eine
   Kernel-Panik nach 10 Sekunden neu startet. Kann GRUB den neuen Kernel nicht laden, lässt `fallback="1"` in `grub.cfg` es
   Eintrag 1 versuchen, das vorherige System. Erreicht das neue System den Notfallmodus, startet `osyr update image fallback` nach
   10 Sekunden neu. *Stromausfall hier:* Das alte System startet. Sein **osyr-boot-ok.service** (`image_confirm`) sieht den
   Probestart-Eintrag, markiert ihn als `unkept` mit dem Grund „the new version did not start“ (die neue Version ist nicht gestartet) und protokolliert es. Beim Desktop-Start
   zeigt **osyr update image notice** es einmal. Die Meldung kann einen Stromausfall nicht von einer schlechten Version unterscheiden; die Person kann es
   mit `osyr update image keep` erneut versuchen.
9. **Der Probestart: Warten auf die Anmeldung und den Desktop.** `image_confirm` schreibt den Eintrag `waiting`.
   *Stromausfall vor der Anmeldung oder bevor der Desktop 45 Sekunden gelaufen ist:* Der nächste Start ist das alte System
   (`grubenv` sagt noch `slot=<old>`), und sein confirm markiert den Eintrag als `unkept` mit „the computer was restarted before
   the new version could be checked“ (der Computer wurde neu gestartet, bevor die neue Version geprüft werden konnte) (`LATE`; nach mehreren Starts „restarted N times“). Ein *geordnetes Herunterfahren hier* ist etwas anderes: **osyr-boot-rearm.service** führt beim Herunterfahren `osyr update image rearm` aus und stellt `try` wieder scharf (insgesamt höchstens 3 Starts), außer die Prüfung war schon gescheitert, sodass der nächste Start wieder die neue Version ist ([[updates#trial]]). Ein Stromausfall führt es nie aus.
10. **Behalten.** Ist das neue System gesund, schreibt confirm `slot=<new>` in `grubenv` (an Ort und Stelle, mit `fsync`),
    dann `SLOT=` in `/etc/osyr/install.conf`, dann entfernt es den Eintrag. *Abbruch nach dem Schreiben von `grubenv`:* Das neue System
    ist das gute. Bleibt der Eintrag übrig, sieht `settled_trial`, dass `grubenv` dieses System bereits startet, und
    stellt nichts scharf, entfernt den Eintrag und protokolliert `trial-record-cleared`; ohne diese Regel würde ein übrig gebliebener Eintrag
    jedes spätere Update ablehnen (`UPDATE_IMAGE_TRIAL`). `migrate` hatte das richtige `SLOT=` schon in die
    `install.conf` des neuen Systems geschrieben, sodass ein Abbruch vor dieser Zeile nichts verliert.

## Wenn der Abbruch in einer Kontoänderung liegt {#accounts}

`osyr people add`, `remove`, `admin` und eine Passwortänderung berühren die Kontodateien des laufenden Slots, und der andere
Slot muss es erfahren ([[people-and-homes#both-slots]]). Der Code macht das durch Vorabschreiben sicher:

1. **accounts_changing** (`people.py`) schreibt eine Notiz nach `/home/.osyr-accounts/pending` (`pending_add`: angehängt, `fsync`),
   *bevor* es `useradd`, `userdel`, `gpasswd` oder `chpasswd` ausführt. Die Notiz nennt den Slot, der die Änderung gemacht hat, und, bei
   einem Entfernen, den Namen und die uid der Person.
2. Nach der Änderung trägt es sie weiter: Es hängt den anderen Slot ein, streicht eine entfernte Person aus dessen Kontodateien und schreibt
   dort die Veraltet-Markierung (`accounts_carry`, `mark_stale`). Die Notiz geht zuerst nach `pending.taking` und wird erst gelöscht,
   wenn das Weitertragen beendet ist (`pending_take`, `pending_done`).
3. *Abbruch irgendwo dazwischen:* Die Notiz liegt noch auf `/home`, das beide Slots sehen. Beim nächsten Start führt
   **osyr-accounts-merge.service** (es läuft nur, wenn die Veraltet-Markierung oder eine Notiz existiert) `image_accounts` vor jeder
   Anmeldung aus. Notizen, die vom **anderen** System geschrieben wurden, bedeuten, dass dieses das ältere ist: Die Konten des anderen Slots werden in
   es zusammengeführt, und die dort entfernten Personen werden herausgenommen. Notizen, die von diesem System geschrieben wurden, werden in den anderen Slot getragen.
4. Eine Notiz für eine Änderung, die dann nicht stattfand, ist harmlos: Der andere Slot führt die Konten dieses Slots unverändert zusammen. Ein
   Entfernen, dessen `userdel` fehlschlug, wird zu einer einfachen „stale“-Notiz (`pending_withdraw`), sodass niemand, der noch da ist,
   gestrichen wird.
5. Kann die Notiz nicht geschrieben werden (`/home` nicht eingehängt, nur lesbar, voll), wird eine Änderung, die etwas wegnimmt
   (`people remove`, Administrator entziehen), abgelehnt, bevor sich etwas ändert; andere Änderungen laufen weiter und werden aus dem
   Speicher weitergetragen.

Ein *Code*-Update (`osyr update code apply`) ist einfacher: Es sichert die alten Dateien, schreibt jede neue Datei unter einem temporären Namen
und benennt sie um, und schreibt den neuen Commit zuletzt (`write_current`: eine temporäre Datei, auf den Datenträger geschrieben und umbenannt, sodass
die Commit-Datei nie leer ist). Nach einem Abbruch beendet derselbe Befehl, erneut ausgeführt, die Dateien, die noch
alt sind.

:::why
Ein Abbruch kann nur einen von drei Datenträgern hinterlassen: einen, auf dem sich nichts geändert hat, einen, auf dem nur der *unbenutzte* Slot beschädigt ist, oder
einen, auf dem das neue System für einen einzigen Versuch scharf gestellt ist. In jedem nennt `grubenv` weiterhin das alte System als das, zu dem
man zurückkehrt. Der Preis ist ehrlich: Ein Abbruch in Stufe 4 kostet die Kopie der vorherigen Version im alten Slot, nicht den Computer.
:::
