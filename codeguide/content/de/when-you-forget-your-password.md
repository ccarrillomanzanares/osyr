---
id: when-you-forget-your-password
title: Was passiert, wenn man sein Passwort vergisst
summary: Das „Forgot your password?“ des Anmeldebildschirms, der Wiederherstellungssatz auf einer Textkonsole und was ein Administrator ohne den Satz tun kann und was nicht.
commit: 4d608411
---

Dieser Ablauf beginnt auf dem Anmeldebildschirm eines **installierten** OSYR, wenn eine Person ihr Passwort nicht mehr weiß. Es gibt
zwei Wege. Mit dem **Wiederherstellungssatz** (den 14 Gruppen aus Buchstaben und Zahlen, die beim Anlegen des
Kontos einmal angezeigt wurden) geht nichts verloren. Ohne ihn kann ein Administrator der Person ein neues Passwort geben, aber die alten Dateien
bleiben gesperrt. Die fett gesetzten Namen sind die Programme, die in jedem Schritt handeln. Warum die Dateien überhaupt an das Passwort
gebunden sind, wird in [[people-and-homes]] erklärt.

## Weg 1: die Person hat den Satz {#phrase}

1. Auf dem Anmeldebildschirm ([[when-you-log-in]]) hat die Liste der Namen am Ende eine Auswahl mehr, **Forgot your
   password?** (`self.users + [self.w["forgot"]]` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}). Die Person geht dorthin
   nach unten und drückt Enter.
2. **osyr-greeter** schreibt eine kleine Markierungsdatei (`recover`) und endet. Das beendet **greetd** und damit mit Absicht den grafischen
   Bildschirm.
3. **osyr-getty** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}) sieht, dass [[glossary#greetd|greetd]] beendet wurde und dass die Markierung existiert. Das ist kein
   Fehler, deshalb fällt es nicht mit seiner Meldung „screen not available“ (Bildschirm nicht verfügbar) auf die Textanmeldung zurück. Es stoppt die eigene
   Benutzersitzung des Bildschirms, schaltet die erste Konsole auf Text, löscht sie und führt die Wiederherstellungskonsole als root aus,
   die auf dieser Konsole liest und schreibt.
4. Die Konsole ist `recover_console` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#recover_console}}. Sie gibt einen Titel und
   eine kurze Erklärung in der Sprache des Anmeldebildschirms aus (die sieben Sprachen von OSYR stehen in `console_words`) und fragt nach dem
   **Benutzernamen**. Eine leere Antwort beendet sie; ein Name, der nicht in der Liste der Personen steht, wird abgelehnt (`no_person`).
5. Bevor sie nach dem Satz fragt, fragt die Konsole [[glossary#pam|PAM]], ob dieses Konto überhaupt wiederhergestellt werden darf
   (`recover_account_ok`). Der benutzte PAM-Dienst ist {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, mit Absicht eng gefasst:
   - `auth` ist `pam_deny.so`: **Niemand authentifiziert sich darüber**, der Satz ist der Beweis;
   - `account` verlangt nur, dass die Person in `osyr-people` ist, nicht von `pam_faillock.so` gesperrt und nicht in `/etc/shadow`
     gesperrt oder abgelaufen ist (`pam_unix.so`);
   - `password` und `session` sind ebenfalls `pam_deny.so`: Dieser Dienst kann über PAM kein Passwort ändern und öffnet nie
     eine Sitzung, und er lädt nie `pam_osyr_home.so`.

   Wird das Konto abgelehnt, sieht die Person `ACCOUNT_LOCKED` und kann einen anderen Namen versuchen.
6. Die Konsole fragt nach dem **Wiederherstellungssatz** (verdeckt getippt). `secret_of` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#secret_of}} prüft zuerst seine Form: Leerzeichen, Bindestriche und Groß-/Kleinschreibung spielen
   keine Rolle, `O`, `I` und `L` werden als `0`, `1` und `1` gelesen, es müssen 14 Gruppen zu je 4 sein, und ein kleiner Prüfwert im
   Satz fängt einen Tippfehler ab. Ein Satz mit einem Tippfehler wird hier abgelehnt („check the 14 groups and type it
   again“, die 14 Gruppen prüfen und erneut tippen) und **nicht gezählt** für die Ratenbegrenzung aus Schritt 8 (der Helfer wird gar nicht aufgerufen).
7. Sie fragt zweimal nach dem **neuen Passwort** (`_new_password`; mindestens 12 Zeichen; der Helfer lehnt dann ein schwaches ab). Die
   Konsole gibt nach drei Runden auf (`tries=3`) oder nach 300 Sekunden Stille (`timeout`).
8. Die Konsole startet **osyr-homekey recover** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, Code in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) und schreibt den Namen, den Satz und das neue Passwort auf dessen Standard-
   eingabe, nie in eine Befehlszeile. Das `Homekey.cmd_recover` des Helfers
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_recover}}):
   - prüft noch einmal, dass der Name eine Person ist und das Konto nicht gesperrt ist (`account_refusal`);
   - wendet die Ratenbegrenzung für diese Person und diese Art von Versuch an (`tries_allowed`): 5 falsche Versuche in 15 Minuten, dann
     einer pro Minute. Darüber hinaus lautet die Antwort `RATE_LIMITED`, und die Konsole fragt nicht mehr;
   - entsiegelt den **Wiederherstellungs-Schützer** der [[glossary#key-file|Schlüsseldatei]] mit dem Satz (`unwrap`, [[glossary#argon2id|argon2id]] und ChaCha20-Poly1305,
     etwa 2 Sekunden, mit Absicht). Ein falscher Satz ist `BAD_SECRET` und wird gezählt;
   - prüft, dass das neue Passwort stark genug ist, und ruft dann `Homekey.change_password` auf: Es fügt einen neuen Passwort-[[glossary#protector|Schlüsselschutz]] hinzu,
     mit dem neuen Passwort versiegelt, führt `chpasswd` aus und verwirft erst dann den alten Passwort-Schützer. Ein Stromausfall
     dazwischen lässt immer ein Passwort übrig, das das Home öffnet. Es behält das `must_change` der Schlüsseldatei, wie es war
     (`clear=False`): Der benutzte Satz kann der sein, den ein Administrator gesehen hat, sodass eine Person, die ihr eigenes
     Passwort und ihren eigenen Satz noch wählen musste, bei der nächsten Anmeldung wie zuvor gefragt wird ([[people-and-homes#must-change]]).
9. Der eigene Schlüssel des Homes ändert sich nie, sodass **nichts im Home neu verschlüsselt wird** und keine Datei verloren geht. Das alte Passwort
   öffnet es einfach nicht mehr. Wie bei jeder Passwortänderung wird die Änderung für den anderen Systemslot festgehalten,
   bevor `chpasswd` läuft, und danach in diesen Slot getragen, sodass er nach einem
   Neustart nicht weiter das alte Passwort akzeptiert (`then_stale_other`; siehe [[updates]]).
10. Bei Erfolg löscht die Konsole den Zähler fehlgeschlagener Anmeldungen der Person (`reset_faillock`: `faillock --user NAME --reset`).
    Ohne das könnten die falschen Versuche mit dem vergessenen Passwort das neue aussperren. Sie sagt „Your new
    password is ready“ (Dein neues Passwort ist bereit) und wartet auf Enter.
11. **osyr-getty** endet, und systemd startet es erneut: Der Anmeldebildschirm kommt zurück, und die Person meldet sich mit dem neuen
    Passwort an wie in [[when-you-log-in]].

Der Satz bleibt gültig. Möchte eine Person einen neuen, ersetzt `osyr people recovery` ihn (das ist `cmd_recovery`; danach
funktioniert der alte Satz nicht mehr).

:::why
Die Wiederherstellung läuft in einer Textkonsole, als root, von `osyr-getty` gestartet, und nicht im grafischen Bildschirm. Der
Bildschirm hat mit Absicht keine Privilegien: Er ist ein Konto ohne Passwort, ohne Home und ohne Netz. Ein Schritt, der
root braucht und mit einem [[glossary#recovery-phrase|Wiederherstellungssatz]] umgeht, gehört nicht dorthin. Der Preis ist, dass der Bildschirm kurz endet; der Gewinn ist,
dass der Code auf dem Bildschirm nie einen Satz sieht.
:::

## Weg 2: kein Satz, ein Administrator setzt zurück {#reset}

Ist auch der Satz verloren, kann niemand die Dateien öffnen: Der Schlüssel, der sie öffnet, ist nur durch das
Passwort und den Satz versiegelt, und es gibt keine Administratorkopie ([[people-and-homes#recovery]]). Was ein Administrator
tun kann, ist, die Person neu zu beginnen.

1. Ein Administrator führt in einem Terminal `osyr people password NAME` aus (`password` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#password}}). Es gibt klar aus, dass die Dateien der Person für sie verloren sind,
   dass sie **weiterhin verschlüsselt** beiseitegelegt werden und dass das „forgot password“ des Anmeldebildschirms besser ist, wenn der Satz
   existiert. Es fragt `[y/N]`.
2. **osyr** startet **osyr-people-root** mit `sudo`; sudo fragt nach dem eigenen Passwort des Administrators
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}}). `root_password` lehnt ab, sich **selbst** zurückzusetzen (`SELF`: `passwd` benutzen)
   und fragt zweimal nach dem neuen Passwort.
3. Innerhalb der Änderung, die für den anderen Slot festgehalten wird (`accounts_changing`), weigert sich der Helfer
   **osyr-homekey reset** (`Homekey.cmd_reset`), solange die Person angemeldet ist (`BUSY`), beendet dann alle Programme der Person
   und entfernt den Schlüssel, falls er noch im Kernel ist ([[people-and-homes#sweep]]), und verschiebt das alte Home **und seine Schlüsseldatei zusammen** nach `/home/.osyr-removed/NAME-DATE-TIME`. Taucht der Satz
   später auf, kann dieser Ordner damit noch geöffnet werden.
4. `cmd_reset` ruft dann `make_home` wie bei einer neuen Person auf: ein neues, leeres, verschlüsseltes Home, eine neue Schlüsseldatei mit einem neuen
   Wiederherstellungssatz und `must_change=True`, wie bei einer Person, die ein Administrator hinzufügt: Das Passwort wurde von einem
   Administrator gewählt, nicht von der Person.
5. Der neue Satz wird angezeigt, und zwei Gruppen davon werden geprüft (`confirm_phrase`, mit `temporary=True`), wie in
   [[when-a-person-is-added]]: Er ist vorläufig, und **osyr** sagt das: „At the next login NAME chooses a password of
   their own and gets a recovery phrase of their own: the ones shown here then stop working.“ (Bei der nächsten Anmeldung wählt NAME ein eigenes Passwort und bekommt einen eigenen Wiederherstellungssatz: Die hier gezeigten funktionieren dann nicht mehr.)
6. Die Person meldet sich mit dem Passwort an, das der Administrator gewählt hat. **osyr-homekey open** meldet `must_change`, deshalb
   startet **osyr-session** `forced_change_main` vor dem Desktop: Die Person muss ein eigenes Passwort wählen,
   nicht dasselbe noch einmal (`SAME_PASSWORD`). `osyr-homekey passwd` ersetzt dann auch den Wiederherstellungssatz und löscht
   die Markierung im selben Schreiben, und die Person sieht ihren neuen eigenen Satz einmal und tippt zwei Gruppen zurück. Lässt sie
   das Passwort leer oder scheitert fünfmal, endet die Sitzung.

Bei einer Person, deren Home vor v0.60 angelegt wurde (ein einfaches Home, keine Schlüsseldatei), ist es einfacher: Nur das Passwort des
Kontos ändert sich, nichts wird verschoben, und `osyr people password` sagt das in seinem Ergebnis.

## Was ein Administrator nicht kann {#limits}

- Ein Administrator **kann nicht** die Dateien einer Person lesen oder das alte Passwort zurückgeben: Es gibt keine Kopie des Schlüssels außerhalb
  der beiden versiegelten Schützer.
- Ein Administrator **kann nicht** sein eigenes Passwort mit dem Befehl zurücksetzen; er braucht den Satz oder einen anderen
  Administrator.
- Eine Person, die weder das Passwort noch den Satz hat, verliert ihre Dateien. Das Zurücksetzen behält die verschlüsselte Kopie nur, damit
  ein später gefundener Satz noch funktioniert.

Die Tests beider Wege stehen in `tests/login_cases.py` (die Konsole) und `tests/homekey_cases.py` (`recover`,
`reset`), ausgeführt mit dem vorgetäuschten Kernel, der in [[tests-and-bench]] beschrieben ist.
