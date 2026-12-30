---
id: updates
title: Updates: signierter Code und neue System-Images
short: Updates
summary: Wie eine neue Version auf einen Computer kommt: signierte Git-Tags für den Code, ein signiertes Manifest für das Image, die Datei-für-Datei-Kopie in den anderen Slot, der Probestart und der Weg zurück.
commit: be28ecde
---

## Warum es diesen Baustein gibt {#why}

OSYR hat keinen Paketmanager ([[the-box]]). Ein Computer bekommt eine neue Version auf einem von zwei Wegen, beide von `osyr update` ausgeführt:

- **Code**: die Skripte, Einstellungen und Python-Dateien im Overlay-Ordner des Images (`board/osyr/rootfs-overlay`). Sie
  werden aus dem Git-Repository des Projekts geholt und über das laufende System kopiert, meist ohne Neustart. Das
  ist `osyr update code`.
- **Image**: ein ganz neues System, in den *anderen* Systemplatz (Slot A oder B, siehe [[boot-and-slots]]) geschrieben, während das
  aktuelle weiterläuft. Der Computer startet es einmal zur Probe und behält es nur, wenn es funktioniert. Das ist
  `osyr update image`. Es gibt es nur bei einem auf einem Datenträger installierten OSYR; der USB-Stick hat einen Slot.

Drei Probleme prägen den Code:

1. **Vertrauen.** Ein Computer darf nie etwas installieren, was das Projekt nicht gemacht hat. Jede Version ist mit einem Schlüssel signiert, der
   nicht auf dem Build-Server liegt, und der Computer prüft die Signatur gegen Schlüssel, die er schon hat.
2. **Eine schlechte Version darf den Computer nicht lahmlegen.** Das alte System bleibt unberührt, bis das neue bewiesen hat,
   dass es funktioniert, und der Weg zurück ist automatisch.
3. **Personen und Passwörter.** Seit v0.60 teilen sich mehrere Personen einen Computer, und jeder Slot hat seine eigene Kopie der
   Kontodateien. Ein Update darf keine hinzugefügte Person und kein geändertes Passwort aus dem anderen Slot verlieren.

Die beiden Abläufe folgen einem Update in der Zeit: [[when-an-update-arrives]] und [[when-power-fails-during-update]].

## Die Befehle {#commands}

Sie werden von `register` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#register}} registriert (die
Image-Befehle von `register` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#register}}). Fast alle brauchen
root; im Chat des Assistenten tippt die Person `/update`.

| Befehl | Was er tut |
| --- | --- |
| `osyr update apply` | der, den man sich merken sollte: auf einem installierten Datenträger eine ganz neue Version, falls es eine gibt (`image_apply`), sonst den Code (`code_apply`); siehe `update_apply` |
| `osyr update undo` | macht das letzte Update rückgängig: ein Code-Update, wenn es dafür eine Sicherung gibt, sonst das Image-Update (`update_undo`) |
| `osyr update code check\|apply\|rollback\|notify` | das Code-Update, in Schritten |
| `osyr update image check\|apply\|rollback\|status\|keep` | das Image-Update, in Schritten; `keep` behält eine neue Version, die bei ihrem ersten Start nicht behalten wurde |
| `osyr update browser status\|notice` | die Version des Browsers und ob sie alt ist; der Browser selbst kommt mit dem Image: [[the-box#other-browser]] |
| `osyr update image confirm\|rearm\|notice\|fallback\|accounts` | nicht für Personen: von systemd-Einheiten und vom Desktop ausgeführt (unten) |

`apply` und `rollback` fragen zuerst: „y/N“ in einem Terminal. Mit `--json` aufgerufen (wie es der Assistent tut) antworten sie
`CONFIRM_REQUIRED` mit einem kurzen Token, und der Befehl wird mit `--confirm TOKEN` erneut ausgeführt. Das Token ist ein Hash dessen, was
geschehen wird, sodass es nichts anderes bestätigen kann (`token_for` in beiden Dateien).

Jeder `update`-Befehl wird in `update.py` von `logged` umhüllt: Fehler, Abstürze, Ablehnungen, die nur „jetzt nicht“ bedeuten, und
jedes erfolgreiche `apply` gehen als eine JSON-Zeile nach `/home/.osyr-update.log` und ins Journal (`log_event`). `/home` wird
von beiden Slots geteilt, sodass das Log das Zurückgehen überlebt; `osyr-diag` sendet seine letzten Zeilen ([[diagnostics]]).

## Wem vertraut wird: Schlüssel und Signaturen {#trust}

Drei kleine Dateien in `/etc/osyr/` bestimmen, wer signieren darf und woher Versionen kommen:

- {{file:board/osyr/rootfs-overlay/etc/osyr/update-signers}}: die öffentlichen Schlüssel, die signieren dürfen, im „allowed signers“-Format
  von `ssh-keygen`, jeder mit seinen `namespaces`: `git` für signierte Tags, `osyr-image` für Image-Manifeste.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update-revoked}}: zurückgezogene Schlüssel; nichts, was sie signiert haben, wird akzeptiert. Der Schlüssel,
  der bis v0.40.0 signiert hat, steht hier.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update.conf}}: woher Versionen kommen (`REPO`, `BRANCH`, `IMAGE_URL`),
  der Kanal (`release`, der Standard, oder `main`, unsigniert und nur für die Entwicklung) und `AUTO_CHECK`. `FILE_UPDATE=no`
  kann hinzugefügt werden, um das Datei-für-Datei-Update auszuschalten.

Eine Adresse in `update.conf` muss mit `https://` beginnen, außer das System ist ein Testsystem (`https_only`; ein Testsystem
hat die Datei `/etc/osyr/testing`, die kein Release mitbringt).

:::note
Diese drei Dateien werden bei einem Image-Update **nie vom alten System übernommen** (`NOT_KEPT` in `image.py`):
sonst würde die geänderte Kopie einer Person einen zurückgezogenen Schlüssel für immer als vertrauenswürdig behalten. Nur die Ja/Nein-Einstellungen `AUTO_CHECK` und
`FILE_UPDATE` aus `update.conf` bleiben (`CONF_KEPT`, `update_conf`). Ein Code-Update behandelt die ersten beiden Dateien genauso
(`TRUST` in `update.py`).
:::

### Signierte Tags: der Code {#code-trust}

`osyr update code` holt das Repository mit git nach `/var/lib/osyr/src` und ruft
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#verified_tag}} auf. Es nimmt das höchste `v*`-Tag mit einer
gültigen Signatur eines Schlüssels aus `update-signers` (`git verify-tag`, mit der Liste der zurückgezogenen) und trägt seinen eigenen Namen
*im* signierten Text (`tag_inside`; ein signiertes Tag, das unter einem anderen Namen angeboten wird, wird übersprungen). Dieses Tag darf nicht
vor dem zuletzt angewendeten Release signiert sein und nicht mehr als einen Tag (`CLOCK_MARGIN`) der Uhr des Computers voraus datiert sein;
sonst wird das Update abgelehnt.

Name und Datum des zuletzt angewendeten Releases werden in `/var/lib/osyr/release` festgehalten (`record_release`). Das ist eine Untergrenze:
eine alte signierte Version, die erneut angeboten wird, wird abgelehnt (`NoRelease`); eine Untergrenze, die nach der Uhr liegt, erklärt
`floor_problem`.

### Das signierte Manifest: das Image {#image-trust}

Ein Image wird von einer kleinen Textdatei beschrieben, `osyr.img.xz.manifest`, mit ihrer Signatur (`.manifest.sig`). `latest`
lädt beide herunter, und {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#verify}} prüft die Signatur mit
`ssh-keygen -Y verify` im Namespace `osyr-image`. Das Manifest enthält die Version, den Commit und die sha256 des
komprimierten Images, der Root-Partition darin und (für das Datei-für-Datei-Update) der Dateiliste. Ein Root wird
nie behalten, wenn das Geschriebene nicht zum signierten Hash passt.

Das Manifest hat außerdem ein `EXPIRES`-Datum, 90 Tage nach seiner Erstellung (`--days` in `image-manifest.py`). Ein Computer lehnt ein
abgelaufenes Manifest ab (`expired`): Ohne Datum könnte ein Server für immer dieselbe alte signierte Version zeigen. Der Uhr
wird nicht allein vertraut: `today` nimmt das späteste aus der Uhr, dem Build-Datum des laufenden Images und dem Datum des zuletzt
angewendeten Releases.

Die Version geht nie zurück: `is_newer` fragt git, ob der neue Commit vom installierten abstammt. Images, die vor dem Neustart der Geschichte des Repositorys am 12. Nov 2026 gebaut wurden, werden stattdessen nach Datum verglichen.

## Code-Updates: Drei-Wege-Merge {#code}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_apply}} kopiert die geänderten Overlay-Dateien. Die
Person kann manche bearbeitet haben, deshalb vergleicht `plan` für jede Datei **base** (der installierte Commit), **new** (das Release)
und **current** (die Datei auf dem Datenträger):

| Situation | Ergebnis |
| --- | --- |
| nur das Release hat sie geändert | die neue Datei wird installiert |
| nur die Person hat sie geändert | sie bleibt |
| beide haben sie geändert | die Datei der Person bleibt, die neue liegt daneben als `<file>.osyr-new`; für `update-signers` und `update-revoked` gewinnt jedoch die neue |
| das Release hat sie entfernt | entfernt, wenn unberührt, behalten, wenn die Person sie geändert hat |

Bevor irgendetwas angefasst wird, werden die alten Dateien mit einer `manifest.json` nach `/var/lib/osyr/updates/<date>/` kopiert;
`code_rollback` stellt sie so wieder her, wie sie waren (Besitzer, Modus, Links). Dateien werden unter einem temporären Namen geschrieben und an ihren
Platz verschoben (`write_file`), sodass ein Skript nie halb geschrieben ist. Der Commit, bei dem der Code steht, `/var/lib/osyr/code-commit`
(`CURRENT`), wird genauso von `write_current` ersetzt, samt seinem Ordner auf den Datenträger geschrieben, sodass ein Stromausfall
den alten oder den neuen Commit hinterlässt, nie eine leere Datei. Nichts unter `home/` wird gelesen oder geschrieben: root arbeitet nie im
Ordner einer Person (`USER_AREA`). Änderungen, die ein neues Image brauchen (Kernel, `package/`, die [[glossary#defconfig|defconfig]]), werden nur aufgelistet
(`IMAGE_PATHS`; das Signierskript der Version gehört dazu).

Dann fragt `go_live` {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py#plan}}, was geschehen muss, damit kein
Neustart nötig ist:

- die meisten Befehle, Bibliotheken und Einstellungen werden bei jeder Nutzung gelesen: nichts zu tun;
- einige Dienste werden neu gestartet (`SERVICE_FILES`: das Modell, die Firewall, die Energiedienste ...);
- Teile der Sitzung ([[glossary#sway|sway]], die Leiste, die Leerlaufsperre, Benachrichtigungen, der Chat) werden nach `/run/osyr/session-reload` geschrieben,
  und der Chat startet sie neu, wenn er von `/update` zurückkehrt (`SESSION_FILES`);
- alles, was beim Start gelesen wird (`REBOOT_PREFIXES`), **und jede Datei, die es nicht kennt**, verlangt einen Neustart, die sichere Voreinstellung.

## Image-Updates: der andere Slot {#image}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_apply}} ist lang, weil jeder Schritt eine Stelle ist, an der
der Strom ausfallen kann ([[when-power-fails-during-update]]). Kurz:

1. `image_check`: das Manifest herunterladen und prüfen, Versionen vergleichen, sagen, wie viel heruntergeladen würde.
2. Auf einem Rechner mit verschlüsselten Homes eine Version unter 0.60 ablehnen, die sie nicht öffnen kann (`homekey_gap`). Nachdem der
   Slot geschrieben ist, sucht dieselbe Prüfung darin nach `osyr-homekey`, dem [[glossary#pam|PAM]]-Modul und den [[glossary#fscrypt|fscrypt]]-Optionen des Kernels.
3. Ablehnen, wenn ein Probestart nicht abgeschlossen ist (`boot_pending`, siehe [[updates#refusals]]).
4. Die Person fragen. Dann die Slot-Sperre nehmen und in `_apply_to_slot` die Kontoänderungen des anderen Slots in dieses
   System zusammenführen ([[updates#accounts-merge]]) und **den Probestart-Eintrag löschen**.
5. Das neue System im anderen Slot aufbauen, Datei für Datei oder aus dem ganzen Image (unten).
6. Den Zustand des Systems hineinbewegen (`migrate`), seinen Code auf das neueste signierte Release bringen (`sync_code`), die
   A/B-Dienste aktivieren (`enable_units`).
7. Zuletzt schreibt `set_boot` die Dateien von [[glossary#grub|GRUB]], und `write_trial` hält fest, dass das neue System im Probestart ist.

Solange es läuft, existiert die Datei `/run/osyr/no-idle`, sodass der Computer nicht in den Ruhezustand geht.

### Datei für Datei {#file-by-file}

Nennt das Manifest eine Dateiliste (`has_files`; aus mit `FILE_UPDATE=no`), wird das neue System aus dem
laufenden aufgebaut. Die Liste wird beim Veröffentlichen von {{file:scripts/image-files.py#build}} erzeugt: eine Zeile pro Eintrag des
Roots des Images mit allen Attributen und sha256, und ein komprimiertes *Objekt* pro unterschiedlichem Dateiinhalt (große Modelle
haben keines: Sie werden vom laufenden System kopiert). Die sha256 der Liste steht im signierten Manifest, sodass jedes Byte und
jedes Attribut von der Signatur des Releases abgedeckt ist.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#files_update}} prüft, dass das neue System in den Slot passt,
legt dort ein frisches ext4-Dateisystem an (`mkfs.ext4`), und `fill_tree` geht die Liste durch: Eine Datei, deren sha256 zu der des
laufenden Systems passt, wird kopiert (`copy_verified`); die anderen werden als Objekte heruntergeladen (`fetch_objects`, mit `curl -q`, das keine `.curlrc` des Homes liest, nach
`/home/.osyr-update-objects`) und entpackt (`unpack_object`), jedes gegen seine sha256 geprüft. Dann wird der Slot wieder
**nur lesend** eingehängt, und `verify_tree` prüft jeden Eintrag gegen die Liste (Typ, Modus, Besitzer, Zeit, Links, Attribute,
Inhalt) und dass sonst nichts da ist.

Hat sich wenig geändert, werden nur ein paar Megabyte heruntergeladen. Würden die nötigen Objekte mehr als die Hälfte des gesamten
Downloads ausmachen (`files_limit`) oder mehr als 2.000 sein (`MAX_OBJECTS`), wird stattdessen das ganze Image genommen: eine fortsetzbare
Anfrage, als ein Hash geprüft. Dasselbe geschieht bei jedem Fehler: `_apply_to_slot` protokolliert ein `fallback`-Ereignis und macht mit
dem ganzen Image weiter.

### Das ganze Image {#whole-image}

`download` holt das Image nach `/home/.osyr-update`, setzt nach einem Abbruch fort und prüft Größe und sha256. Hat
dieser Computer die Modelle der neuen Version schon, holt es das kleinere `osyr-update.img.xz` (den Root ohne die
Modelle) und kopiert seine eigenen Modelle hinein (`plan`, `copy_models`). `write_root` schreibt die Root-Partition als Strom in den anderen
Slot, bildet dabei den Hash und vergleicht mit `ROOT_SHA256`. Dann `e2fsck`, eine neue zufällige UUID (`tune2fs -U random`:
GRUB findet den Root über die UUID, und der Stick hat dieselbe) und `resize2fs`.

### Den Zustand mitnehmen {#migrate}

Der neue Root ist ein sauberes Image. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#migrate}} kopiert hinein,
was diesen Computer zu *diesem* Computer macht: Sprache, Hostname, Maschinen-ID, Zeitzone, SSH-Hostschlüssel, WLAN- und Bluetooth-Daten,
Crontabs und einiges mehr (`COPY_FILES`, `COPY_DIRS`; nicht `/etc/subuid` und `/etc/subgid`, die die Konten-Zusammenführung mitnimmt, und nicht `/etc/login.defs`, wo die eigene Kopie des neuen Images die richtige ist), den Klon des Code-Repositorys, die geänderten Dateien der Person
in `/etc/osyr` (`merge_osyr_conf`, ein [[glossary#three-way-merge|Drei-Wege-Merge]] wie oben), die Untergrenze von `/var/lib/osyr/release` und die `/home`-Zeile
von `fstab`, mit hinzugefügtem `nosuid,nodev` (`home_line`). Der gespeicherte Prompt des Modells wird nur mitgenommen, wenn es höchstens
eine Person gibt ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#carry_llama_slot}}): der neueste ganze Prompt (`prefix-...`) und der neueste Kopf
(`head-...`, der Anfang des Prompts vor dem ersten Anwendungswerkzeug). Der Kopf geht auch allein mit: seit v0.73.0 speichert das Vorauslesen zuerst den Kopf, und ein langsamer Computer hat vielleicht nur den Kopf. Jeder geht durch `carry_one`: nur eine Datei mit der Nummer der
einzigen Person, geöffnet ohne Links zu folgen (`open_newest_slot`, weil das Modellkonto Links in diesen Ordner legen könnte), unter einem vorläufigen
Namen kopiert und umbenannt, und nur mit genug Platz. Ein Fehler wird gemeldet, und das Update geht weiter: Es ist nur ein Cache ([[model-server#saved-prompts]]). Orte, die auf dem verschlüsselten Home-Datenträger liegen, werden nicht im Klartext kopiert
(`privstate`, siehe [[people-and-homes]]). Auch die Konten werden zusammengeführt (unten).

## Probestart, Behalten und Rollback {#trial}

GRUB liest zwei Einstellungen aus `/osyr/grub/grubenv` auf der Boot-Partition ([[boot-and-slots]]; das GRUB-Skript wird
von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}} geschrieben):

- `slot` ist das gute System, das, das immer startet;
- `try` bedeutet „dieses andere einmal starten“. GRUB löscht es, während es es startet.

Nach einem erfolgreichen `apply` ist `slot` noch das alte System und `try` das neue. Das neue startet also **einmal**. Geht
etwas schief, ist der nächste Start das alte, ohne dass jemand etwas tun muss.

**Bestätigen.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}} führt
`osyr update image confirm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_confirm}}) bei jedem
Start eines installierten Systems aus. Bei einem Probestart schreibt es `slot=<dieses>` in [[glossary#grubenv|grubenv]], aber erst, nachdem `healthy` das
bestätigt: Jemand hat sich auf [[glossary#tty1|tty1]] angemeldet, sway antwortet an seinem Socket und der Modelldienst ist nicht ausgefallen, beides 45 Sekunden
am Stück (`STABLE`), innerhalb von 300 Sekunden (`HEALTH_WAIT`) nach der Anmeldung. Bis zur Anmeldung wartet es, so lange es dauert,
denn ein Datenträger ohne Verschlüsselung fragt am tty1 nach dem Passwort; eine Abmeldung während der Prüfung lässt es wieder auf eine Anmeldung warten. Das Erreichen des Multi-User-Ziels genügt nicht: Bei einem
defekten Grafikstack wird es trotzdem erreicht, an einer Textkonsole. Ist das neue System nicht gesund, vermerkt confirm
`unkept` mit dem Grund, informiert einen Administrator auf dem Bildschirm und lässt grubenv, wie es ist: Der nächste Neustart geht zurück. Ist die Prüfung vorbei, startet die Unit `osyr-old-firefox.service`. Ist diese Version die behaltene, entfernt dieser Dienst die
Browser-Kopie, die die Versionen v0.69.0 bis v0.76.0 heruntergeladen haben ([[the-box#other-browser]]).

**Ein geordnetes Herunterfahren während der Prüfung.** Eine Person kann den Computer herunterfahren, während die neue Version noch geprüft wird, und das ist keine gescheiterte Prüfung. {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service}} tut nichts, wenn sie startet, aber ihr `ExecStop` führt `osyr update image rearm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_rearm}}) aus, während das Herunterfahren sie stoppt. Die Einheit ist so geordnet, dass sie vor `osyr-boot-ok` und dem Modelldienst stoppt. Unter der Sperre schreibt `rearm` wieder `try` (zuerst grubenv, dann den Eintrag als `pending`), aber nur, wenn alles Folgende gilt: Der Eintrag gehört zu diesem System, ist noch `waiting` und ohne Problem; ein Shutdown-Job ist eingereiht (`shutting_down`: ein Neustart über `kexec` liest `try` nie, also ist er keiner); confirm hat keine Fehlermarke hinterlassen (`FAILING`, `/run/osyr-image-failing`, geschrieben, solange der Desktop oder das Modell nach `FAIL_GRACE` Sekunden ausfällt) und das Modell läuft; und der Eintrag zählt weniger als `MAX_STARTS` (3) Starts (confirm addiert bei jedem Start eins zu `starts`). Eine neue Version kostet also höchstens drei Starts. Ein Hängenbleiben, ein Absturz oder ein Stromausfall führt die Einheit nie aus: `try` wurde von GRUB gelöscht, und die vorherige Version startet wie bisher. Eine gescheiterte Prüfung, ein Behalten und ein Rollback gehen vor einem erneuten Scharfstellen: confirm nimmt `try` wieder weg (`_disarm`), wenn die Prüfung scheitert, und ein confirm eines schon gescheiterten Probestarts beginnt nie einen neuen. Während die Prüfung läuft, bekommt die Person eine Meldung (`CHECKING`, einmal pro Start), und eine weitere, wenn die Version behalten wird (`KEPT`).

**Der Eintrag.** `/home/.osyr-image-trial` (`TRIAL`) ist eine kleine JSON-Datei, die beide Slots sehen. Sie nennt den Slot im Probestart,
seinen Image-Commit, die Zahl der `starts` und einen Zustand: `pending` (scharf gestellt), `waiting` (der Probestart wartet auf die Anmeldung) oder `unkept` (mit dem
Grund). Jeder Eintrag hat eine zufällige ID, und confirm schreibt nur, solange der Eintrag noch der eigene ist (`still`). Kommt das alte
System nach einem gescheiterten Probestart zurück, markiert sein confirm den Eintrag als `unkept` (`NO_START` oder `LATE`), und beim Start des
Desktops zeigt `osyr update image notice` eine Meldung, bis sie geschlossen wird (`image_notice`).

**Notfallmodus.** Fällt das Probesystem in den Notfallmodus, führt ein Drop-in von `emergency.service`
`osyr update image fallback` aus, das 10 Sekunden wartet und ins vorherige System neu startet.

**Behalten und Rollback.** `image_keep` schreibt auf dem neuen System sofort `slot`; vom alten System aus führt es die Konten zusammen,
bewegt den Zustand erneut in den neuen Slot und stellt einen weiteren Probestart scharf. `image_rollback` macht den anderen Slot wieder
zum guten, mit dem aktuellen Zustand darin; enthält dieser Slot eine neue Version im Probestart, tut es stattdessen, was keep tut,
sodass die Prüfung nicht übersprungen wird. `apply` und `rollback` lehnen ein System ab, das die Homes der Personen nicht öffnen kann
(`UPDATE_IMAGE_NO_HOMES`).

### Ablehnungen und Sperren {#refusals}

`apply` ändert nie, was die Person oder das System für den nächsten Start eingestellt hat, und schreibt nie den Slot, den GRUB als
nächsten startet:

| Code | Wann | Was zu tun ist |
| --- | --- | --- |
| `UPDATE_IMAGE_TRIAL` | das laufende System ist eine neue, noch nicht behaltene Version (wird noch geprüft oder `unkept`) | warten, sie behalten oder zurückgehen |
| `UPDATE_IMAGE_RESTART_FIRST` | ein Behalten oder ein Rollback ist in grubenv scharf gestellt, und der Computer wurde nicht neu gestartet | neu starten, dann aktualisieren |
| `UPDATE_IMAGE_BUSY` | `keep` oder `rollback`: ein anderes Apply, Keep oder Rollback hält den anderen Slot. `apply`: dieser Slot ist eingehängt | warten und erneut ausführen |

Die ersten beiden werden als „später“ protokolliert, nicht als Fehler (`LATER`). Ein übrig gebliebener Probestart-Eintrag eines Systems, das grubenv bereits
startet (der Strom fiel direkt nach confirm aus), wird von `settled_trial` entfernt, sodass er nicht für immer jedes Update ablehnt.

Zwei Sperrdateien halten die Befehle auseinander: `/run/osyr-update.lock` (`LOCK`, kurze Schritte am Probestart-Eintrag und an grubenv)
und `/run/osyr-update-slot.lock` (`SLOT_LOCK`, gehalten, während der andere Slot gelesen, geschrieben oder hineingemerged wird). Ein zweites
`apply` wartet darauf; `keep` und `rollback` lehnen sofort ab. Wer Konten ändert, versucht beide Sperren höchstens 5
Sekunden lang (`other_slot_free`); sind sie belegt, bleibt die Änderung als Notiz stehen, und das Update trägt sie mit, wenn es loslässt
(`accounts_later`).

## Konten: die Zusammenführung zwischen den Slots {#accounts-merge}

Jeder Slot hat seine eigenen `/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/gshadow`, `/etc/subuid` und `/etc/subgid`. Die
Homes der Personen und ihre Schlüsseldateien liegen auf `/home`, geteilt. Wenn der Computer also den anderen Slot startet, muss dieser Slot
dieselben Personen kennen ([[people-and-homes#both-slots]]). Die Regeln stehen in `merge_accounts` in `image.py`; die Schreibseite
sind `accounts_note` und `accounts_carry` in `people.py`:

- **Eine Person, die nur auf einer Seite ist, wird** der anderen hinzugefügt. Eine Person auf beiden nimmt die Zeile der Seite, die als neuer gilt.
- **Entfernte Personen bleiben entfernt.** Eine Zusammenführung fügt nur hinzu, deshalb wird ein Entfernen als eigener Schritt mitgetragen (`drop_account`, mit der
  uid der Person, sodass eine neue Person mit demselben Namen nicht berührt wird).
- **Administratoren.** In `wheel` und `osyr-people` (`MANAGED_GROUPS`) ersetzt die Mitgliedschaft der neueren Seite die der anderen
  für jede Person, die sie hat, sodass das Abnehmen der Administratorrolle auf beiden Slots hält. Haben beide Slots sich seit der letzten
  Einigung geändert (beide tragen die Veraltet-Markierung), bleibt eine Person nur in diesen Gruppen, wenn beide Seiten es sagen, außer das lässt
  gar keinen Administrator übrig (`_admins_left`).
- **Passwörter.** In diesem Fall, in dem beide geändert haben, gewinnt die zuletzt geänderte Shadow-Zeile; am selben Tag die Seite, die zuletzt
  lief (`_newer_password`).
- **Das Werkskonto.** Das Image bringt die Person `osyr` des Sticks mit, mit dem Werkspasswort. Hat das System, aus dem zusammengeführt wird, Personen, aber kein solches
  Konto, wird die Kopie des neuen Slots verworfen (`drop_stick_user`), sodass ein Update nie ein bekanntes Passwort
  zurückbringt.
- **Bereiche untergeordneter IDs** (von rootlosen Containern benutzt) werden zusammengeführt, außer sie überlappen den einer anderen Person
  (`merge_subids`). Eine Person kann mehrere Bereiche haben (`usermod --add-subuids` gibt einen zweiten): alle werden übernommen (`_subid_lines` liest die Dateien als Listen von Zeilen, und `_write_table` nimmt dafür eine einfache Liste); ein Bereich, der den einer anderen Person überlappt, bleibt zurück und der Name wird gemeldet, während die übrigen Bereiche der Person weiterkommen, und die Zeilen anderer Namen im Ziel bleiben, wie sie sind.

**Erst aufschreiben.** Jede Kontoänderung wird zuerst in `/home/.osyr-accounts/pending` notiert (`pending_add`; Ordner von root,
Modus 0700, angehängt und synchronisiert, und nur solange `/home` eingehängt ist), dann ausgeführt, dann in den anderen Slot getragen:
Dieser Slot bekommt die Markierung `/var/lib/osyr/accounts-stale` (`mark_stale`), und entfernte Personen werden aus ihm gestrichen. Die Notiz
wird erst gelöscht, wenn das Mittragen erledigt ist (`pending_take`, `pending_done`). Bei jedem Start führt
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}, falls die Markierung oder eine Notiz existiert, `osyr update image accounts`
(`image_accounts`) vor jeder Anmeldung aus. `apply`, `keep` und `rollback` machen zuerst dieselbe Zusammenführung, bevor sie den anderen
Slot schreiben.

**Die Dateien schreiben.** Jede Kontodatei wird ganz von `_write_table` ersetzt: eine neue Datei (nie über einen Link),
geschrieben und auf den Datenträger geschrieben (`fsync`), über die alte umbenannt, dann der Ordner geschrieben. Die Dateien werden
in fester Reihenfolge geschrieben, `ACCOUNT_FILES`: zuerst die untergeordneten Bereiche (`merge_subids`), dann `shadow`, `gshadow`, `group`
und **zuletzt** `passwd`. Ein Name existiert für die Anmeldung nur durch seine `passwd`-Zeile, sodass ein Abbruch irgendwo vor dem letzten
Umbenennen das System für die Anmeldung so lässt, wie es war, plus höchstens Zeilen, die niemand benutzen kann; und eine wiederholte Zusammenführung sieht
das `passwd` des Ziels noch, wie es war, und entscheidet gleich. `drop_account` nutzt dieselbe Reihenfolge. Die Veraltet-Markierung und die
Notizen werden erst nach der Zusammenführung entfernt, sodass eine vom Strom abgebrochene Zusammenführung beim nächsten Start erneut läuft.

:::note
Vor dem Fix von v0.60.0 war die Reihenfolge `passwd` zuerst, ohne `fsync`, und ein Abbruch konnte eine gerade hinzugefügte Person in
`passwd`, aber nicht in `shadow` hinterlassen. `merge_accounts` repariert auch das: Eine Person, die beide Seiten mit derselben uid und
Gruppe haben und die im `shadow` des Ziels fehlt, aber in dem der Quelle steht (`half`), wird als hinzugefügt behandelt (das
Passwort der Quelle, eigene Gruppe und Mitgliedschaften), und eine eigene Gruppe einer Person, die ohne ihre `gshadow`-Zeile gefunden wird, bekommt sie zurück.
:::

## Veröffentlichen: wie eine Version entsteht {#publishing}

Dieser Teil läuft auf dem Build-Server und auf dem Computer des Besitzers, nicht auf Computern.

1. **Bauen.** `make` baut `osyr.img`, aus einem sauberen Commit. Die Version braucht einen Eintrag in `web/changelog.html`.
2. **Erster Lauf: `scripts/publish.sh img vX.Y.Z`.** Er pusht `main` (das Signierskript holt den Commit von
   GitHub), komprimiert das Image, und {{file:scripts/image-manifest.py}} schreibt das Manifest (die sha256 von allem,
   `EXPIRES`) und das kleine Update-Image ohne Modelle; mit `OSYR_FILE_UPDATE=1` erzeugt es auch die Dateiliste und
   die Objekte (`files_build`, das `scripts/image-files.py` aufruft). Der Schlüssel liegt **nicht** auf dem Server: Das Manifest wird
   *unsigniert* geschrieben; das Skript vermerkt die wartende Version (Version, Commit und sha256 des Manifests) in
   `build/pending-release`, gibt aus, was auszuführen ist, und hält an.
3. **Signieren, auf dem Computer des Besitzers.** Auf einem Computer mit OSYR führt der Besitzer `osyr release sign` aus: Das Image enthält
   das Skript ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py}} führt es aus, nur für eine Person an
   einem Terminal; der Assistent kann das nicht). Anderswo ist es `sh sign-release.sh`. Ohne Argumente liest das Skript diesen Vermerk vom Server (drei Zeilen,
   jede auf ihre genaue Form geprüft); die Werte können auch ausgeschrieben werden. Der Schlüssel wird in `~/.ssh` gesucht, (`OSYR_KEY` wählt einen anderen Pfad). {{file:scripts/sign-release.sh}} holt dann den Commit von GitHub, zeigt ihn und
   fragt. Es signiert das Tag `vX.Y.Z` (mit „OSYR vX.Y.Z“ und der sha256 des Images darin) und das Manifest, prüft beide
   gegen die `update-signers` genau dieses Commits und sendet sie erst dann zum Server.
4. **Zweiter Lauf, derselbe Befehl.** (Beide Läufe von `img`, `vbox` und `hyperv` fragen zuerst `scripts/weekly-guard.py`, ob der wöchentliche Build den Build-Ordner hält, und halten an, wenn ja: [[build-and-image#weekly]]; ein Skript des Projekts, nicht im Image.) Er pusht `main` und das Tag, prüft die Signatur des Manifests und dass das Tag
   die sha256 dieses Images nennt, und veröffentlicht dann das Update-Image, das Image, die Liste und die Objekte und das Manifest
   **zuletzt** (wer es liest, findet schon, was es nennt), wobei er von außen prüft, dass die Website dieselben
   Bytes ausliefert. Sobald die Signatur gut ist, entfernt er `build/pending-release`. `scripts/publish.sh vbox` erzeugt danach die VirtualBox-`.ova`. `scripts/publish.sh hyperv` erzeugt genauso `osyr.vhdx.zip` (experimentell, nicht auf Hyper-V getestet): eine dynamische VHDX von 32 GiB, mit `qemu-img` geprüft und in QEMU mit BIOS und mit UEFI gestartet, dann in eine Zip-Datei gepackt. Vor den Images veröffentlicht er das Paket des Browsers (`browser_publish`, nach `releases/browser/`), damit
   sich der veröffentlichte Quellcode bauen lässt; beide Läufe prüfen zuerst, dass das Paket da ist und das ist, das der Commit des
   Images festlegt (`browser_check`).
5. **Keine neue Version in 90 Tagen?** {{file:scripts/renew-manifest.sh}} erzeugt dasselbe Manifest mit einem späteren `EXPIRES`,
   auf dieselbe Weise signiert (`sign-release.sh renew`).

{{file:scripts/render-web.py}} füllt die Vorlagen der Website mit dem Veröffentlichten, und {{file:scripts/make-og.py}}
erzeugt das Vorschaubild, das soziale Netzwerke zeigen.
{{file:scripts/publish-prune.sh}} entfernt aus `build/`, was eine Veröffentlichung zurücklässt, und nur Dateien, die die
Website bereits Byte für Byte ausliefert (oder ältere). {{file:scripts/release.sh}} signierte Tags mit einem Schlüssel auf dem Server
bis v0.40.0 und wird seit v0.41.0 nicht mehr benutzt.

Es füllt sechs Seiten: die Hauptseite, „Über", die Ergebnisse (der gemessene Vergleich des Modells mit einem größeren), die Hilfe, das Änderungsprotokoll und die Downloads; `publish.sh` kopiert dieselben sechs.

:::why
Der Release-Schlüssel berührt nie den Build-Server, sodass jemand, der dort eingebrochen ist, ein Image bauen, aber keines signieren könnte.
Der Computer prüft zweimal mehr: Das Manifest muss den Hash dessen nennen, was er herunterlädt, und die signierte Liste muss
zu jeder Datei passen, die er schreibt.
:::

## Die tägliche Prüfung {#check}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} startet
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service}} 15 Minuten nach dem Start und dann täglich
(`Persistent=true`, sodass ein Computer, der aus war, nachholt; bis zu 30 Minuten zufällige Verzögerung). Der Dienst führt
`osyr update code notify` (`code_notify`) als root aus, mit systemd-Grenzen, und **installiert nichts**. Ist `AUTO_CHECK=yes`,
prüft er auf ein neues Image (installierter Datenträger), dann auf neuen Code, und informiert einen Administrator einmal pro Version
(`notify_once`, gemerkt in `/var/lib/osyr/update-notified`; `send_to_admin` in `notify.py` hebt die Meldung für den
nächsten Administrator auf, der sich anmeldet, falls keiner am Bildschirm ist). Kein Netz wird stillschweigend übersprungen. `osyr sys fix` kann die Prüfung
bis zu 24 Stunden pausieren ([[diagnostics]]).

## Was das nicht leistet {#limits}

- Nichts installiert sich von selbst: Eine Person sagt immer Ja.
- Ein Code-Update kann den Kernel oder den Bootloader eines laufenden Systems nicht ändern: Die kommen mit einem Image.
- Auf dem Kanal `main` wird keine Signatur geprüft, und die Frage sagt das jedes Mal.
- Der Update-Code läuft als root und vertraut dem signierten Tag; er kann nicht vor einem gestohlenen Signierschlüssel schützen, der
  noch nicht zurückgezogen ist.
