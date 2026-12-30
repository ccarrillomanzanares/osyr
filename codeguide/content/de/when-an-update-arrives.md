---
id: when-an-update-arrives
title: Was passiert, wenn ein Update eintrifft
summary: Die tägliche Prüfung, die Meldung, die Signatur und die Kopie in den anderen Slot, der Probestart und das Behalten der neuen Version oder der Weg zurück.
commit: be28ecde
---

Dieser Ablauf folgt einem neuen **System-Image** (nicht nur neuem Code) auf einem auf einem Datenträger installierten OSYR, von dem Tag an, an dem das
Projekt es veröffentlicht, bis der Computer es behalten hat. Die fett gesetzten Namen sind die Programme, die in jedem Schritt handeln. Die
Bausteine werden in [[updates]] erklärt; was geschieht, wenn mittendrin der Strom ausfällt, steht in
[[when-power-fails-during-update]].

## Der Computer erfährt es {#finds-out}

1. **systemd** startet {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} 15 Minuten nach dem
   Start und dann einmal am Tag. War der Computer zu dieser Zeit aus, läuft die Prüfung, wenn er eingeschaltet wird.
2. Der Timer startet `osyr-update-check.service`, das `osyr update code notify` als root ausführt: `code_notify` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_notify}}. Es hält sofort an, wenn `AUTO_CHECK` in
   `/etc/osyr/update.conf` nicht `yes` ist.
3. Auf einer installierten Festplatte ruft es `image_check` auf ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_check}}).
   Es lädt `osyr.img.xz.manifest` und seine `.sig` von `IMAGE_URL` herunter, prüft die Signatur gegen die Schlüssel in
   `/etc/osyr/update-signers` (`verify`), lehnt ein Manifest nach seinem `EXPIRES`-Datum ab und fragt git, ob der Commit,
   den es nennt, neuer ist als der installierte (`is_newer`). Ohne Netz sagt es das und versucht es morgen erneut.
4. Gibt es eine neuere Version, informiert **notify_once** einen Administrator einmal pro Version: eine Desktop-Meldung
   „New OSYR version available ... type /update in the OSYR chat“ (Neue OSYR-Version verfügbar ... im OSYR-Chat /update tippen). Ist ein Administrator am Bildschirm, sieht er sie jetzt;
   sonst wartet sie auf den nächsten Administrator, der sich anmeldet. Es wurde nichts installiert.

## Die Person sagt Ja {#apply}

5. Im Chat tippt ein Administrator `/update`. Das führt `osyr update apply` (`update_apply`) aus, das erneut prüft
   und **image_apply** aufruft. Der Befehl lehnt zuerst eine Version ab, die verschlüsselte Homes nicht öffnen kann
   (`UPDATE_IMAGE_NO_HOMES`), und, anhand des Probestart-Eintrags, ein vorheriges Update, das noch im Probestart ist (`UPDATE_IMAGE_TRIAL`). Er
   sagt, wie viel heruntergeladen wird, und fragt „Update now?“ (Jetzt aktualisieren?). Noch wurde nichts geändert.
6. Nach dem Ja nimmt `image_apply` die Slot-Sperre und liest in `_apply_to_slot` `grubenv`: Ein Behalten oder Rollback, das
   noch auf einen Neustart wartet, wird hier abgelehnt (`UPDATE_IMAGE_RESTART_FIRST`). Dann führt es in dieses System alle
   Kontoänderungen zusammen, die der andere Slot gemacht hat und die dieser noch nicht gesehen hat (`image_accounts`), und entfernt den alten Probestart-
   Eintrag. Ab hier wird der andere Slot neu geschrieben.
7. Es baut das neue System im anderen Slot auf. Normalerweise **Datei für Datei** (`files_update`): ein frisches Dateisystem, jede
   Datei vom laufenden System kopiert, wenn ihr Hash zur signierten Liste passt, nur die geänderten Dateien heruntergeladen, und
   dann alles zurückgelesen und gegen die Liste geprüft. Schlägt das fehl, lädt es stattdessen das ganze Image herunter und schreibt es.
8. Es bewegt den Zustand dieses Computers in das neue System (`migrate`): Sprache, Zeitzone, WLAN und Bluetooth, die
   Konten (Personen, Passwörter, Administratoren), die geänderten Einstellungen der Person in `/etc/osyr` und, auf einem Computer mit einer Person, der neueste gespeicherte Prompt des lokalen Modells (`carry_llama_slot`: der ganze Prompt und sein Kopf, der Kopf auch, wenn er allein da ist), damit die erste Antwort nach dem Update nicht aufs Lesen warten muss. `sync_code` bringt dann den Code des neuen Systems auf das
   neueste signierte Release.
9. Zuletzt schreibt `set_boot` die Dateien von [[glossary#grub|GRUB]]: `slot=` bleibt das **alte** System, `try=` nennt das **neue**. `write_trial`
   hält „neues System im Probestart“ in `/home/.osyr-image-trial` fest. Der Befehl endet mit „Restart the computer to start
   it.“ (Den Computer neu starten, um es zu starten.)

## Der Probestart {#trial}

10. Die Person startet neu. **GRUB** liest `grubenv` ([[boot-and-slots]]): `try` ist gesetzt, also startet es das neue System
    **einmal** und löscht `try`, bevor es das tut.
11. Sind die Konten dieses Systems als veraltet markiert oder warten Notizen über Kontoänderungen, führt **osyr-accounts-merge.service**
    sie zusammen, bevor sich jemand anmelden kann ([[people-and-homes#both-slots]]).
12. **osyr-boot-ok.service** ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}}) führt
    `osyr update image confirm` aus, `image_confirm`. Es sieht, dass der laufende Slot nicht der ist, den `grubenv` gut nennt, also
    ist das ein Probestart: Es schreibt den Eintrag als `waiting` und beginnt zu beobachten.
13. Die Person meldet sich an ([[when-you-log-in]]). Confirm vermerkt die Zeit der Anmeldung und prüft alle paar Sekunden, dass
    [[glossary#sway|sway]] antwortet und das Modell nicht ausgefallen ist.

## Behalten oder zurück {#kept}

14. Haben beide 45 Sekunden gehalten (confirm gibt auf, wenn sie nicht innerhalb von 5 Minuten nach der Anmeldung hochgekommen sind), schreibt es `slot=` als dieses System in
    `grubenv`, aktualisiert `SLOT=` in `/etc/osyr/install.conf` und entfernt den Probestart-Eintrag. Ab jetzt ist dies das gute
    System, und das alte im anderen Slot ist die vorherige Version, zu der `osyr update image rollback` zurückgeht.
    Ist die Prüfung zu Ende, startet die Unit auch {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}. Nur wenn die laufende Version die behaltene ist,
    löscht sie die Kopie von Mozillas Firefox, die Versionen bis v0.76.0 nach `/home/.osyr/firefox` herunterluden und die der vorige Slot brauchte.
15. Kommen der Desktop oder das Modell nicht rechtzeitig hoch, schreibt confirm `unkept` mit dem Grund, zeigt dem Administrator eine kritische
    Meldung und ändert `grubenv` **nicht**. Der nächste Neustart geht zurück zum alten System.
16. Erreicht das neue System confirm gar nicht (der Kernel lädt nicht, eine Panik, Notfallmodus, der Computer
    wurde vor der Anmeldung neu gestartet), ist der nächste Start trotzdem das alte System, weil `grubenv` sich nie geändert hat. Der Notfallmodus
    bei einem Probestart startet nach 10 Sekunden von selbst neu (`osyr update image fallback`). Das eigene confirm des alten Systems markiert den Probestart dann als
    `unkept`, und beim Desktop-Start sagt `osyr update image notice` „The new OSYR version was not kept“ (Die neue OSYR-Version wurde nicht behalten), mit dem Hinweis, wie man es
    erneut versucht (`osyr update image keep`).

:::note
Eine Person, die den Computer geordnet herunterfährt, während die neue Version geprüft wird, verliert den Probestart nicht.
Beim Herunterfahren führt **osyr-boot-rearm.service** `osyr update image rearm` aus, das `try` wieder scharf stellt, wenn bisher nichts
gescheitert ist und weniger als drei Starts verbraucht sind; der nächste Start ist wieder die neue Version. Ein Stromausfall oder ein
Absturz führt es nicht aus, diese enden also weiter, wie Schritt 16 sagt. Siehe [[updates#trial]]. Während die Prüfung läuft, sagt es eine Desktop-Meldung,
und eine weitere sagt, wenn die Version behalten wird.
:::

:::why
Alles vor Schritt 9 kann ohne Schaden fehlschlagen: In das laufende System wird nie geschrieben. Alles danach
entscheidet eine kleine Datei, die GRUB liest, und der Standard dieser Datei ist das alte System. Eine neue Version wird
nur behalten, wenn die Person sie wirklich hat benutzen können.
:::
