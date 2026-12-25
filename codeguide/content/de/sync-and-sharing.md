---
id: sync-and-sharing
title: Sync zwischen Geräten und Dateien teilen
short: Sync & Teilen
summary: Der verschlüsselte Sync der Geräte einer Person über den Sync-Server und das Senden von Dateien an ein Handy im Heimnetz.
commit: 4d608411
---

## Warum es diesen Baustein gibt {#why}

Zwei getrennte Anliegen leben hier, mit einer Gemeinsamkeit: Daten verlassen den Computer, deshalb achtet der Code genau darauf, wer sie lesen darf.

- **Sync.** Eine Person hat vielleicht einen Computer und ein Handy (oder zwei Computer). Sie möchte auf allen dieselben Notizen, Dokumente, Kalendereinträge, Chats
  und Assistenten-Erinnerungen haben, ohne sie einer Firma zu übergeben. OSYR hält die Daten **auf dem Gerät versiegelt**
  und nutzt einen kleinen Server nur als Briefkasten für versiegelte Einträge.
- **Teilen.** Die Person möchte ein Foto aufs Handy legen oder eines davon holen, ohne Kabel, Cloud-Konto oder App auf dem Handy.
  `osyr share` stellt die Dateien für ein paar Minuten im Heim-WLAN bereit und zeigt einen QR-Code.

Beides sind Befehle der Person selbst. Der Assistent darf `osyr sync` nicht ausführen, und `osyr share` fragt die Person jedes Mal.

## Sync: die Idee {#sync}

Die Regel lautet: **Der Server kann nichts lesen.** Jeder Eintrag (eine Notiz, ein Kalendereintrag, ein Chat) wird auf dem Gerät mit AES-256-GCM versiegelt,
bevor er es verlässt, mit einem Schlüssel, den der Server nie bekommt. Der Server hält nur eine Liste undurchsichtiger Blobs
mit zufällig wirkenden Namen und einen Zähler. Das vollständige Protokoll steht in `docs/SYNC-PROTOCOL.md`; dieser Abschnitt folgt dem Code.

Das Paket {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/}} besteht aus diesen Teilen:

| Datei | Aufgabe |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/cli.py}} | die Befehle `osyr sync on`, `add`, `join`, `now`, `devices`, `forget`, `off` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/keys.py}} | die Schlüssel, Eintragsnamen, das Versiegeln, das Koppeln und die Schlüsselrotation |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/crypto.py}} | AES-256-GCM, X25519 und HKDF, über `ctypes` aus `libcrypto` von OpenSSL aufgerufen |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/xwing.py}} | der Post-Quanten-Schlüsselaustausch (X-Wing), auch für private Anrufe genutzt ([[calls]]) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py}} | ein Sync-Durchlauf: was gesendet wird, was geholt wird, was bei einem Konflikt geschieht |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/sources.py}} | die Arten von Daten, die synchronisiert werden, und wie jede gelesen und geschrieben wird |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/state.py}} | was dieses Gerät zwischen den Durchläufen behält |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/client.py}} | der HTTP-Client des Servers (nur Standardbibliothek; https, außer für `127.0.0.1` in Tests; keine Weiterleitungen) |

### Was synchronisiert wird {#sources}

`sources.py` hat für jede Art eine eigene Quelle:

| Art | Wo sie liegt | Eintrags-ID |
| --- | --- | --- |
| note | `~/Notes/*.md` | der Dateiname |
| doc | `~/Documents`: `.odt .ods .odp .pdf .md .txt` | der Pfad darin |
| event | `~/Calendar/agenda.ics`, ein Eintrag pro Termin | die UID des Termins |
| chat | `~/.local/share/osyr/chats/*.json` | der Dateiname |
| memory | `~/.local/share/osyr/memory.json`, ein Eintrag pro Notiz | ein Hash ihres Textes |

Was von einem anderen Gerät kommt, wird wie jede Eingabe von außen geprüft: Ein Link wird nie verfolgt (`O_NOFOLLOW`), Pfade bleiben im Ordner
der Quelle, versteckte Ordner (`.versions`, `.trash`) werden übersprungen, und eine Datei über `MAX_CONTENT` (47 MiB) wird nicht synchronisiert. Schreibvorgänge sind atomar.
Eine von einem anderen Gerät überschriebene Notiz behält ihre frühere Fassung in `.versions`, und eine von einem anderen Gerät gelöschte landet in `.trash`.

### Schlüssel und Versiegeln {#keys}

Das erste Gerät erzeugt einen zufälligen Schlüssel `K` (Epoche 1) und einen Namensschlüssel (`SyncKeys.new`). Der Name eines Eintrags auf dem Server ist
`HMAC(name_key, kind + NUL + id)`, auf 32 Hex-Zeichen gekürzt (`item_name`), sodass der Server weder Art noch Namen sieht. Ein Eintrag ist
`OSY1 || epoch || AES-256-GCM(...)`, an seinen Namen gebunden (`seal_item`), sodass der Server einen Eintrag nicht gegen einen anderen austauschen kann.
Schlüssel und Geräteidentität liegen in `~/.local/share/osyr/sync/keys.json` (Modus 0600 in einem Ordner mit 0700; abgelehnt, wenn die Datei für andere offen ist).

### Ein Gerät hinzufügen: das Koppeln {#pairing}

Ein neues Gerät braucht `K`, und es muss ihn auf einem Weg bekommen, den der Server nicht verfälschen kann. Die Schritte, wie `add` und `join` in `sync/cli.py` sie ausführen:

1. Auf dem ersten Gerät führt die Person `osyr sync add` aus. Der Server liefert einen kurzen **Einladungscode** (8 Buchstaben, 10 Minuten gültig). Er wird
   auf dem Bildschirm angezeigt, mit einem QR-Code, wenn `qrencode` vorhanden ist.
2. Auf dem neuen Gerät führt die Person `osyr sync join <server>` aus und tippt den Code ein (der Code wird abgefragt, nicht in der Befehlszeile übergeben: andere
   Benutzer können Befehlszeilen lesen).
3. Das neue Gerät sendet zuerst eine **Verpflichtung** (Commitment) auf seine Schlüssel und seine ID (`commit`, Fach `b_commit`). Erst danach sendet das einladende Gerät
   ein nur für diese Kopplung erzeugtes Schlüsselpaar, und das neue Gerät sendet seine Schlüssel. Weil zuerst verpflichtet wird, kann der Server keine passenden Schlüssel auswählen.
4. Beide Bildschirme zeigen **6 Ziffern**, berechnet über beide Schlüssel und beide IDs (`check_digits`). Die Person sagt auf dem ersten Gerät nur dann Ja, wenn
   das zweite dieselben Ziffern zeigt.
5. Das erste Gerät versiegelt `K` für das neue (`wrap_for_pairing`) mit einem Schlüssel, der aus einem **X-Wing**-Austausch mit dem [[glossary#x-wing|X-Wing]]-Schlüssel des neuen Geräts und aus einem
   X25519-Austausch zwischen dem Kopplungsschlüssel und dem X25519-Schlüssel des neuen Geräts gebildet wird. Ein
   Server, der die Verpackung heute speichert, kann sie daher auch später mit einem Quantencomputer nicht öffnen. Danach bestätigt es das Gerät und trägt es in die versiegelte
   Liste `devices` ein.

Wird auf andere Weise abgebrochen (ein Nein, eine Zeitüberschreitung), vergisst der Server das Gerät, das sich mit dem Code angemeldet hatte. Das allererste Gerät wird mit einem **Einrichtungscode** erstellt, den der
Administrator des Servers erzeugt (`sync-server.py add-space`).

### Ein Sync-Durchlauf {#cycle}

`osyr sync now` ist das, was {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service}} ausführt, gestartet von
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer}}. Der Timer ist **standardmäßig aus**: Die Befehle sagen der Person, sie solle
`systemctl --user enable --now osyr-sync.timer` ausführen. Eingeschaltet läuft er zwei Minuten nach dem Start und dann 5 Minuten nach dem Ende jedes Laufs (`OnUnitInactiveSec=5min`), mit niedriger Priorität (`Nice=10`, Leerlauf-E/A).
Der Dienst tut nichts, solange `~/.local/share/osyr/sync/keys.json` nicht existiert.

Die Engine ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py#Engine}}, Methode `cycle`) arbeitet in zwei Phasen:

- **Hoch.** Jede Quelle wird durchsucht. Ein Eintrag, dessen Inhalt vom zuletzt synchronisierten abweicht, wird versiegelt und mit dem nächsten Zähler dieses Geräts in seinem
  **Versionsvektor** gesendet (eine kleine Tabelle „Gerät -> wie viele Änderungen es gemacht hat“, die verrät, welche von zwei Fassungen die neuere ist). Beim Hochladen wird angegeben, welche Version erwartet wird (`If-Seq`); ein 409
  bedeutet, dass jemand anderes zuerst geschrieben hat, und die beiden werden zusammengeführt.
- **Runter.** Die Änderungen des Servers seit der zuletzt gesehenen Sequenznummer werden geholt und geöffnet. Eine Version, die älter als die bekannte ist, wird ignoriert (ein Replay);
  eine neuere wird lokal geschrieben, wenn sich die lokale seit dem letzten Sync nicht geändert hat; sonst ist es ein **Konflikt**.

Die Regel bei Konflikten lautet: **Nichts geht verloren.** Eine Notiz, ein Dokument oder ein Chat behält die lokale Fassung und schreibt die andere daneben als
`<name> (from <device>).<ext>`, und der Assistent wird in seiner nächsten Runde informiert. Bei Kalendereinträgen gewinnt die spätere Zeit, und der andere landet in `.versions` der Agenda;
bei Erinnerungsnotizen bleiben beide. Eine Änderung gewinnt immer gegen eine Löschung, und Löschungen reisen als kleine versiegelte Löschmarken.

### Ein Gerät vergessen {#forget}

`osyr sync forget <name>` ist für ein verlorenes oder weggegebenes Gerät. Der Server weist es ab sofort ab, und das Gerät, auf dem der Befehl läuft, **rotiert den Schlüssel**: Ein neues `K` bei
Epoche+1 wird für jedes verbleibende Gerät verpackt (`wrap_rotation`), und die Einträge werden damit erneut versiegelt (`start_reseal`), sodass das vergessene Gerät nicht lesen kann, was
danach geschrieben wird. Die anderen Geräte übernehmen den neuen Schlüssel bei ihrem nächsten Sync. Daten, die es schon hatte, sind natürlich weiterhin darauf.

### Wer es ausführen darf {#only-person}

Die Befehle gehören der Person. `run` in `sync/cli.py` lehnt mit `USER_ONLY` ab, wenn es mit `--json` oder aus einer Chat-Sitzung heraus (`OSYR_CHAT_SESSION`) aufgerufen wird,
und die Befehle, die ändern, wer dabei ist, lehnen ohne Terminal ab. Außerdem weigert es sich, als root zu laufen (`NOT_AS_ROOT`).

## Der Sync-Server {#server}

{{file:scripts/sync-server.py}} ist ein Python-Server aus der Standardbibliothek (HTTP und SQLite), der „die verschlüsselten Einträge der OSYR-Geräte einer Person aufbewahrt; er kann sie nicht lesen“. Er lauscht
hinter Apache unter `/osyr-sync/v1/`. Seine Ressourcen, in `route`: `enroll`, `invite`, `changes`, `devices`, `pairing/<slot>`, `items/<name>`, `keys/<device>`.

- Ein **Bereich** (space) ist der Speicher einer Person, mit einer Größengrenze (`DEFAULT_QUOTA`, 2 GiB). Der Administrator legt einen auf dem Server mit `add-space` an, das den Einrichtungscode einmal ausgibt; `list-spaces` und `remove-space` sind die anderen
  beiden Admin-Befehle, die auf dem Server laufen, nie über HTTP.
- Tokens, Einrichtungscodes und Einladungscodes werden nur als SHA-256-Hashes gespeichert. Einrichtungscodes gelten 7 Tage (`SETUP_TTL`), Einladungscodes 10 Minuten (`INVITE_TTL`).
- Falsche Codes werden pro Adresse (`WRONG_PER_ADDRESS`) und insgesamt (`WRONG_ALL`) begrenzt. Ein Eintrag ist höchstens 64 MiB groß (`MAX_ITEM`).
- Der Kopplungscode reist in einem Header (`X-Pair-Code`), nicht in der URL, weil URLs in den Logs des Webservers landen. Namen, Tokens und Adressen werden nicht protokolliert.
- Ein JSON-Body wird als striktes UTF-8 dekodiert; einer, der das nicht ist oder tiefer verschachtelt ist, als Python parsen kann, bekommt `400`.

## `filekey.py`: Geheimnisse im Ruhezustand auf dem Handy {#filekey}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py}} ist ein kleiner Helfer für die Handy-App. Auf dem Computer sind die geheimen Dateien von Anrufen und Sync normale Dateien mit Modus 0600 in Ordnern mit 0700, geschützt durch die
Verschlüsselung der Festplatte. Die Android-App fügt eine Schicht hinzu: Sie gibt jedem Python-Programm einen Schlüssel (selbst vom Android-Keystore geschützt) über die Standardeingabe, und `set_key` sorgt dafür, dass die
Schreiber geheimer Dateien diese als `MAGIC || nonce || AES-256-GCM(...)` versiegeln, mit dem Dateinamen in den authentifizierten Daten, damit eine versiegelte Datei nicht an die Stelle einer anderen gelegt werden kann. Ohne Schlüssel
(der Computer) tun `seal` und `open` nichts, und jede Datei ist Byte für Byte wie zuvor. Wo eine Datei existiert, aber nicht geöffnet werden kann, lösen die Leser `Locked` aus und behandeln das nie als „noch keine Datei“, sodass eine neue Anrufidentität oder neue Sync-Schlüssel
nie versehentlich über eine intakte Datei hinweg erzeugt werden.

## Dateien mit einem Handy teilen {#share}

`osyr share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py}}) hat drei Formen:

| Befehl | Was er tut |
| --- | --- |
| `osyr share <files...> [--minutes N]` | die Dateien bereitstellen; das Handy scannt einen QR-Code und lädt sie herunter (mehrere Dateien: ein Zip) |
| `osyr share receive [--minutes N]` | das Handy öffnet eine Seite, wählt Dateien aus und sendet sie; sie landen in `~/Downloads/phone` |
| `osyr share stop` | beendet, was gerade geteilt wird |

Der Standard sind 10 Minuten (`DEFAULT_MINUTES`), höchstens 60. Warum einfaches HTTP und nicht HTTPS: Ein Handy zeigt bei einem selbstsignierten Zertifikat eine beängstigende Warnung (und bringt den Leuten bei, sie wegzuklicken), und für eine Adresse des Heimnetzes
gibt es kein öffentliches Zertifikat. Der Kopf von `share.py` listet auf, was es trotzdem sicher macht.

### Die Schritte {#share-steps}

1. **Wo bin ich?** `lan.current()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py}}) findet das Heimnetz: eine physische Schnittstelle (WLAN oder Kabel, nie ein VPN, eine Container-Bridge oder der Loopback) mit einer privaten IPv4-Adresse
   (10/8, 172.16/12, 192.168/16) in einem Subnetz, das nicht größer als ein /16 ist. Eine öffentliche Adresse wird abgelehnt.
2. **Die Person fragen.** `start` erzeugt eine Frage, die das Netz (den Namen des WLANs oder „das Kabel“) und jede Datei nennt, mit einem Bestätigungs-Token. Im Chat ist das die eigene Frage des Befehls
   (`CONFIRM_REQUIRED`), die nie mit „immer“ beantwortet wird. Dateien, die Geheimnisse sind (`zones.hidden`: Passwörter, Schlüssel), werden abgelehnt.
3. **Die Dateien einmal öffnen**, nach dem Ja (`Share`), und ein **zufälliges 128-Bit-Token** erzeugen (`secrets.token_urlsafe(16)`), das in die Adresse kommt: `http://<address>:<port>/<token>/`. Die Adresse wird nie auf einen Pfad abgebildet.
4. **Lauschen**, nur auf der Adresse des Heimnetzes, an einem zufälligen Port (`Server`).
5. **Die Firewall für diesen Port öffnen** mit `osyr-share-port` (siehe unten).
6. **Den QR-Code zeigen**, in einem Fenster (`window_qr`) oder im Terminal; die Adresse wird über eine Datei oder eine Pipe übergeben, nie in der Befehlszeile.
7. **Bereitstellen** bis zum Download, zum Zeitlimit, zu Strg+C oder zu `osyr share stop`; danach werden Port, Fenster und Dateien geschlossen. Nur Adressen aus dem Heim-Subnetz werden beantwortet (`allowed`); ein falsches Token zählt, und nach `BAD_MAX` (50) falschen Anfragen
   hört es auf (`PROBED`).

Das Empfangen schreibt nur nach `~/Downloads/phone`, unter einem bereinigten Namen, der nie eine Datei ersetzt, mit Grenzen: 4 GiB pro Datei, 8 GiB insgesamt, 500 Dateien, und immer bleibt `RECEIVE_KEEP_FREE` (1 GiB) auf dem Datenträger frei.
Das Werkzeug-Protokoll hält Anzahlen, Größen und Dauern fest, nie Namen, Adressen oder das Token.

### Einen Firewall-Port öffnen {#share-port}

Die Firewall weist normalerweise alles Eingehende ab ([[security-hardening]]). Ein Teilen braucht einen Port, der zum Heim-Subnetz offen ist. Dazu ist root nötig, und die Person soll nicht bei jedem Teilen ein Passwort brauchen. Deshalb:

- {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share}} erlaubt den Mitgliedern von `osyr-people`, `/usr/lib/osyr/osyr-share-port open *` und `close *` ohne Passwort auszuführen, und sonst nichts. Der Name sortiert mit Absicht nach `wheel`: sudo nutzt die letzte passende Regel.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port}} läuft als root und prüft alles selbst: Der Port liegt zwischen 1024 und 65535, die Minuten zwischen 1 und 60; das Subnetz bestimmt es selbst (nie vom Aufrufer übernommen);
  es öffnet einen Port nur, wenn ein `osyr share`-Prozess der Person, die sudo aufgerufen hat (`SUDO_UID`), **in diesem Moment auf ihm lauscht**, an der Heimadresse (es liest `/proc/net/tcp` und dann, welcher Prozess diesen Socket hält);
  und nie mehr als `MAX_OPEN` (2) Ports gleichzeitig. So kann kein anderes Programm es nutzen, um die Firewall zu öffnen.
- Der Port kommt **mit einem Timeout** (die Minuten plus eins) in die [[glossary#nftables|nftables]]-Menge `share4` der Tabelle `inet osyr`. Wird `osyr share` beendet, schließt der Kernel den Port, wenn die Zeit um ist. Ein Neuladen der Firewall leert die Menge.
  Das Schließen braucht keine Prüfungen, da es nur Zugriff entzieht.

## Was das nicht leistet {#limits}

- Sync verbirgt **Inhalte**, nicht **dass man synchronisiert**: Der Server sieht, wie viele Einträge es gibt, ihre Größen, wann sie sich ändern und von welcher Adresse. Die Namen der Einträge sind verborgen.
- Ein Gerät, das synchronisiert und dann vergessen wurde, behält, was es schon hatte.
- Ein Teilen nutzt einfaches HTTP im Heimnetz: Wer im selben WLAN den Datenverkehr beobachten kann, könnte die Datei während des Downloads sehen. Das Token, der einmalige Download und das kurze Zeitlimit begrenzen, was er damit anfangen könnte.
- OSYR weiß nicht, welches WLAN das eigene ist: Es fragt jedes Mal.
