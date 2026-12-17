---
id: when-a-person-is-added
title: Was passiert, wenn ein Administrator eine Person hinzufügt
summary: osyr people add im Terminal bis zur ersten Anmeldung der neuen Person: sudo, das Konto, das verschlüsselte Home, der Wiederherstellungssatz und der andere Slot.
commit: c450bb41
---

Dieser Ablauf folgt einem Befehl, `osyr people add ana`, den ein Administrator auf einem **installierten** OSYR tippt, bis
Ana sich zum ersten Mal anmeldet. (Auf dem USB-Stick wird der Befehl abgelehnt: Der Stick hat nur eine Person.) Die fett gesetzten Namen sind
die Programme, die in jedem Schritt handeln. Was die Bausteine sind und warum ein Home pro Person verschlüsselt wird, steht in
[[people-and-homes]]; diese Seite folgt nur der Reihenfolge der Ereignisse.

## Bevor etwas läuft {#before}

1. Der Administrator öffnet ein Terminal und tippt `osyr people add ana` (mit `--admin` wird Ana auch
   Administratorin). **osyr** ([[osyr-cli]]) findet den Befehl in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#add}}. Es weigert sich,
   ohne Terminal weiterzumachen (`NEEDS_TERMINAL`: Die Fragen werden nie im Chat gestellt, und der Assistent darf
   nur `osyr people list` ausführen) und auf dem Stick (`STICK`). Es prüft auch schon den Namen
   (`name_refusal` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}}: Kleinbuchstaben, Ziffern, `_` und
   `-`, bis zu 32 Zeichen, kein Systemname, kein vorhandenes Konto).
2. **osyr** ruft `run_root` auf, das den root-Helfer {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} über
   `sudo` startet. **sudo** fragt in diesem Terminal nach dem **eigenen** Passwort des Administrators. Die Regel für die Gruppe `wheel`
   ist `%wheel ALL=(ALL:ALL) ALL` (`/etc/sudoers.d/wheel`): Es gibt mit Absicht keine Regel, die das Passwort für
   diesen Helfer überspringt. Wer kein Administrator ist, hält hier an (`NOT_ADMIN`).

## Der root-Helfer startet {#root}

3. **osyr-people-root** prüft, dass er als root läuft, setzt seine umask auf 0077, schaltet Core-Dateien aus und macht sich „nicht
   auslesbar“ (`undumpable`), damit kein anderes Programm seinen Speicher lesen kann, solange ein neues Passwort und ein [[glossary#recovery-phrase|Wiederherstellungssatz]]
   darin sind. Dann liest `root_main` in `people.py` den Befehl und ruft `root_add` auf.
4. `root_add` prüft der Reihe nach: dass dies eine installierte Festplatte ist; dass der Datenträger überhaupt ein verschlüsseltes Home geben kann
   (`encryption_problem`: Ein vor v0.60 installierter Computer hat keinen Ordner für die Home-Schlüssel oder ein `/home` ohne
   Verschlüsselungsunterstützung und wird zur Neuinstallation aufgefordert); und noch einmal den Namen, jetzt mit den echten Kontodateien.
5. Es fragt zweimal nach Anas Passwort (`ask_new_password`, drei Versuche). Die Regel (`password_problem`): mindestens
   `PASSWORD_MIN_LEN` (12) Zeichen und nichts, was `factorypw.refusal` ablehnt (das [[glossary#factory-password|Werkspasswort]], der
   Name, eine Tastaturreihe, ein Wort, das jeder versucht). Der Grund ist streng: Dieses Passwort ist auch der Schlüssel zu Anas Dateien.

## Das Konto und das Home werden angelegt {#create}

6. Bevor sich etwas ändert, ruft `accounts_changing` `accounts_note` auf, das eine Zeile in die Pending-Datei auf
   `/home` schreibt, die sagt, dass die Konten dieses Slots sich gleich ändern. Beide Systemslots sehen `/home`, sodass, wenn der Strom auf halbem Weg
   ausfällt, der andere Slot trotzdem davon erfährt ([[boot-and-slots]]).
7. `create_account` wählt die Benutzernummer (`next_uid`: über jeder Nummer, die je eine Person hatte, sodass die Nummer einer
   entfernten Person nie an eine neue vergeben wird) und führt `useradd -M -U -u ...` mit den Gruppen `osyr-people` (und
   `wheel` für `--admin`) aus. `-M` bedeutet „kein Home anlegen“: Der Helfer legt es an, vom ersten Moment an verschlüsselt.
8. **osyr-homekey create** ([[people-and-homes#create]], Code in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) läuft.
   Das Passwort kommt auf seiner Standardeingabe; der neue Wiederherstellungssatz kommt auf dem Dateideskriptor 3 zurück. In `make_home`
   legt es das leere `/home/ana` an, zieht einen zufälligen Schlüssel, gibt den Schlüssel dem Kernel, setzt die Verschlüsselungsrichtlinie auf den
   leeren Ordner, schreibt die [[glossary#key-file|Schlüsseldatei]] mit zwei [[glossary#protector|Schlüsselschützern]] (einer vom Passwort versiegelt, einer vom Wiederherstellungssatz),
   kopiert `/etc/skel` in das Home, solange der Schlüssel geladen ist, entfernt den Schlüssel wieder und gibt erst dann den Ordner Ana und setzt ihr Passwort mit `chpasswd`. Weil ein Administrator dieses Passwort gewählt hat, ruft `create_account` es als
   `osyr-homekey create ana --must-change` auf, und die Schlüsseldatei wird mit `must_change` markiert. Dann setzt `people.py` das Passwort noch einmal und entfernt jede Passwortalterung (`set_password`).
9. Schlägt irgendetwas in Schritt 7 oder 8 fehl, wird das Konto wieder entfernt (`userdel`), und das neue Home und die Schlüsseldatei werden
   gelöscht: Es bleibt kein Konto übrig, das sich anmelden könnte, ohne ein verschlüsseltes Home zu haben.

## Der Wiederherstellungssatz {#phrase}

10. **osyr-people-root** zeigt den Satz einmal im Terminal: 14 Gruppen zu je 4 Zeichen (`phrase_of`). Der
    Administrator wird gebeten, ihn auf Papier zu schreiben und dann **zwei** zufällig gewählte Gruppen zurückzutippen
    (`confirm_phrase`, `CONFIRM_GROUPS = 2`; Enter zeigt den Satz erneut, drei falsche Versuche stoppen es). Stimmt es,
    wird der Bildschirm gelöscht. Der Text sagt, dass der Satz **vorläufig** ist (`temporary=True`): Der Administrator gibt ihn
    mit dem Passwort an Ana weiter, und er öffnet ihre Dateien nur bis zu ihrer ersten Anmeldung (Schritt 16).
11. Wird der Satz nicht bestätigt oder tippt der Administrator `cancel`, entfernt `undo_create` das Konto und das
    Home wieder, und das Ergebnis ist `PHRASE_NOT_CONFIRMED`: Niemand wird hinzugefügt. OSYR behält keine Kopie des Satzes, und kein
    Administrator kann Anas Dateien ohne ihn öffnen, sodass ein Satz, den niemand aufgeschrieben hat, schlimmer wäre als kein Konto.

Für skriptgesteuerte Installationen gibt es einen zweiten Weg: `--password-file` und `--phrase-file` zusammen. Der Satz wird dann
in eine neue Datei mit Modus 0600 geschrieben (`write_new_file`), statt angezeigt zu werden.

## Der andere Slot und das Ende des Befehls {#slot}

12. `update_admins_record` aktualisiert die Zeile `ADMINS=` von `/etc/osyr/install.conf`, sodass sie der Gruppe
    `wheel` folgt.
13. Wenn der Block von `accounts_changing` endet, markiert `accounts_carry` den Root des **anderen** Systemslots als veraltet
    (`image.mark_stale`): Beim nächsten Start dieses Slots führt **osyr-accounts-merge** das neue Konto vor jeder
    Anmeldung ein (`osyr update image accounts`, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}). Eine Person in
    einem Slot und nicht im anderen ist genau das Problem, das dies löst; die Regeln stehen in [[updates]]. Konnte die Notiz nicht
    geschrieben werden, geht ein Hinzufügen trotzdem weiter (ein Entfernen würde abgelehnt).
14. **osyr-people-root** gibt eine JSON-Zeile aus (`{"ok": true, ...}`); **osyr** macht daraus „ana was added. ana logs
    in with that password on the login screen, and there chooses a password of their own and gets a recovery phrase
    of their own: yours then stop opening ana's files.“ (ana wurde hinzugefügt. ana meldet sich mit diesem Passwort auf dem Anmeldebildschirm an, wählt dort ein eigenes Passwort und bekommt einen eigenen Wiederherstellungssatz: Ihre öffnen dann anas Dateien nicht mehr.) Der Teil des Administrators ist vorbei.

## Anas erste Anmeldung {#first-login}

15. Beim nächsten Erscheinen des Anmeldebildschirms listet **osyr-getty** die Personen erneut aus `/etc/passwd` und
    `/etc/group` auf, sodass Anas Name da ist. Der Ablauf von hier ist [[when-you-log-in]]: Passwort, [[glossary#pam|PAM]] und
    `osyr-homekey open`, das den Schlüssel entsiegelt.
16. Der Administrator hat Anas erstes Passwort gewählt, deshalb trägt ihre Schlüsseldatei `must_change`. Wenn `osyr-homekey open`
    ihr Home entsiegelt, sagt es das, und das PAM-Modul setzt `OSYR_MUST_CHANGE=1` in ihre Sitzung. **osyr-session --login**
    fragt sie dann, bevor ihr Desktop startet, nach ihrem aktuellen Passwort und einem neuen eigenen
    (`forced_change_main` in `login.py`). Dasselbe Passwort noch einmal wird abgelehnt (`SAME_PASSWORD`). Zuerst schreibt es die
    Erinnerung `~/.local/state/osyr/phrase-due` in ihr Home (`mark_phrase_due`); dann fügt **osyr-homekey passwd** das
    neue Passwort hinzu und streicht in einem letzten Schreiben der Schlüsseldatei das Passwort des Administrators, ersetzt den Wiederherstellungs-Schützer
    durch einen mit einem **neuen Satz** und löscht die Markierung ([[people-and-homes#must-change]]). Der neue Satz kommt in
    der Antwort des Helfers zurück; Ana sieht ihn einmal und tippt zwei Gruppen zurück (`own_phrase_step`), und die Erinnerung verschwindet. Ab
    jetzt öffnen weder das Passwort noch der Satz, die der Administrator gesehen hat, ihr Home (der eigene Schlüssel des Homes bleibt derselbe: [[people-and-homes#limits]]). Lässt sie das Passwort
    leer, endet die Sitzung, und die Frage kommt bei der nächsten Anmeldung wieder; hört sie auf, bevor sie den Satz zurückgetippt hat,
    lässt ihre nächste Anmeldung sie einen weiteren anlegen (`phrase_due_main`). Auf einer Textkonsole laufen dieselben Schritte aus
    `/etc/profile.d/osyr-home.sh` ([[login-and-session#session]]). Ein von einem Administrator veranlasstes Zurücksetzen
    (`osyr people password`) endet genauso; siehe [[when-you-forget-your-password]].
17. Anas Home hat noch keine Datei `firstboot-done`, deshalb läuft **osyr-firstboot** einmal für Ana: die persönlichen Fragen
    (Sprache, Tastatur, Aussehen und ein optionaler eigener Assistent). Seine Passwortfrage wird übersprungen, weil die
    Markierung in Schritt 16 gelöscht wurde. Die Fragen zur Maschine selbst werden
    nur einem Administrator und nur einmal pro Maschine gestellt. Siehe [[install-and-first-start]].

:::why
Der Befehl ist mit Absicht in zwei Teile geteilt. Das Frontend läuft als Administrator und fragt und zeigt nur; der root-
Helfer tut alles Gefährliche, prüft jeden Namen selbst und erhält Geheimnisse nur auf der Standardeingabe. Und das
Konto bleibt nie halb angelegt: Auf jeden Schritt, der fehlschlagen kann, folgt sein Rückgängigmachen, und der andere Slot wird
**vor** der Änderung informiert, nicht danach, sodass ein Stromausfall nichts verliert.
:::

## Was schiefgehen kann {#fails}

| Was geschieht | Der Ergebniscode |
| --- | --- |
| ein nicht erlaubter oder schon verwendeter Name | `BAD_NAME`, `SYSTEM_NAME`, `EXISTS` |
| das Passwort ist zu kurz oder zu einfach | `WEAK_PASSWORD` |
| kein Passwort gewählt | `NO_PASSWORD` |
| der Satz wurde nicht richtig zurückgetippt | `PHRASE_NOT_CONFIRMED` |
| eine alte Installation ohne Home-Schlüssel | `NO_ENCRYPTION` |
| Ausführung vom USB-Stick | `STICK` |
| bei der ersten Anmeldung wird das Passwort des Administrators als neues noch einmal getippt | `SAME_PASSWORD` |

Die Befehle für Personen werden ohne root von `tests/people_cases.py` getestet, wobei die Testattrappen aus
[[tests-and-bench]] den Kernel ersetzen.
